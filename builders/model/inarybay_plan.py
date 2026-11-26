"""inarybay.atz, part three: the analysis every target generator shares (the crate's codegen.rs without its code
emission): the nodes and nets of a scope, a node's dependencies in a pass, the order its code runs in, which
streams a scope reads, and the schema's validation. See inarybay.py for the module's description."""

from ..source_builder import entry
from .inarybay_graph import ROLE_READER, ROLE_WRITER, is_kind, match_kind

FUNCTIONS = [
    "all_nodes",
    "all_nets",
    "serial_before",
    "resolve_to",
    "collect_ports",
    "dependencies",
    "exhaustive",
    "provided_in",
    "visit",
    "order",
    "is_isolated",
    "is_stream_root",
    "stream_root",
    "needs_seek",
    "seeks_from_end",
    "validate",
    "validate_node",
    "validate_schema",
    "schema_text",
    "scope_text",
]


def _key(builder, uid):
    return builder.module_builder.as_(uid, builder.module_builder.types_constkey())


def functions(builder, library, top):
    scope_type = library.record_type("scope")
    node_type = library.record_type("node")
    port_type = library.record_type("port")
    net_type = library.record_type("net")
    first, second, third = library.argument_element(0), library.argument_element(1), library.argument_element(2)
    nodes_type = builder.list_type(node_type)

    # all_nodes(scope): the scope's nodes and those of the scopes nested in them (not entering procedures)
    library.define_function(
        top,
        "all_nodes",
        scope_type,
        nodes_type,
        builder.sequence(
            builder.let("__nodes", library.new_list(library.body_record_type("node"))),
            builder.foreach(
                builder.field(builder.use("arg"), "nodes"),
                "__node",
                builder.sequence(
                    builder.push(builder.use("__nodes"), builder.use("__node")),
                    builder.foreach(
                        library.call("nested", builder.use("__node")),
                        "__scope",
                        builder.foreach(
                            library.call("all_nodes", builder.use("__scope")),
                            "__nested_node",
                            builder.push(builder.use("__nodes"), builder.use("__nested_node")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__nodes")),
        ),
    )
    # all_nets(scope): the nets touched by the scope's nodes (all of them), ordered by their first port
    library.define_function(
        top,
        "all_nets",
        scope_type,
        builder.list_type(net_type),
        builder.sequence(
            builder.let(
                "__seen",
                builder.map_new(
                    builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
                ),
            ),
            builder.let("__nets", library.new_list(library.body_record_type("net"))),
            builder.foreach(
                library.call("all_nodes", builder.use("arg")),
                "__node",
                builder.foreach(
                    builder.field(builder.use("__node"), "ports"),
                    "__port",
                    builder.sequence(
                        builder.let("__net", library.call("net_of", builder.use("__port"))),
                        builder.let("__key", _key(builder, builder.field(builder.use("__net"), "uid"))),
                        builder.if_only(
                            builder.not_(builder.call_method(builder.use("__seen"), "has", builder.use("__key"))),
                            builder.sequence(
                                builder.call_method(
                                    builder.use("__seen"), "put", builder.tuple(builder.use("__key"), library.true())
                                ),
                                # insert by the first port's creation sequence
                                builder.let(
                                    "__sequence",
                                    builder.field(
                                        library.first(builder.field(builder.use("__net"), "ports")), "sequence"
                                    ),
                                ),
                                builder.push(builder.use("__nets"), builder.use("__net")),
                                builder.let(
                                    "__j",
                                    builder.module_builder.operator_sub(
                                        library.length(builder.use("__nets")), builder.int_of(1)
                                    ),
                                ),
                                library.while_(
                                    "__loop",
                                    library.and_(
                                        builder.module_builder.operator_gt(builder.use("__j"), builder.int_of(0)),
                                        builder.module_builder.operator_gt(
                                            builder.field(
                                                library.first(
                                                    builder.field(
                                                        library.get(
                                                            builder.use("__nets"),
                                                            builder.module_builder.operator_sub(
                                                                builder.use("__j"), builder.int_of(1)
                                                            ),
                                                        ),
                                                        "ports",
                                                    )
                                                ),
                                                "sequence",
                                            ),
                                            builder.use("__sequence"),
                                        ),
                                    ),
                                    library.set_at(
                                        builder.use("__nets"),
                                        builder.use("__j"),
                                        library.get(
                                            builder.use("__nets"),
                                            builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.use("__j"),
                                        builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                    ),
                                ),
                                library.set_at(builder.use("__nets"), builder.use("__j"), builder.use("__net")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__nets")),
        ),
    )
    # serial_before(node): the serial node before it in its scope, if any
    library.define_function(
        top,
        "serial_before",
        node_type,
        nodes_type,
        builder.sequence(
            builder.let(
                "__previous",
                builder.record(
                    entry("value", library.new_list(library.body_record_type("node"))), entry("done", library.false())
                ),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "scope", "serial_nodes"),
                "__serial_node",
                builder.if_only(
                    builder.not_(builder.field(builder.use("__previous"), "done")),
                    builder.if_else(
                        library.same(builder.use("__serial_node"), builder.use("arg")),
                        builder.module_builder.set(builder.field(builder.use("__previous"), "done"), library.true()),
                        builder.module_builder.set(
                            builder.field(builder.use("__previous"), "value"),
                            library.new_list(library.body_record_type("node"), builder.use("__serial_node")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("__previous"), "value")),
        ),
    )
    # resolve_to((port, scope)): the node of `scope` that must run for the port's node to have run: the node itself,
    # the nesting node of the scope it is nested in, or none when it is outside the scope
    library.define_function(
        top,
        "resolve_to",
        builder.tuple(port_type, scope_type),
        nodes_type,
        builder.module_builder.labeled(
            "__body",
            builder.sequence(
                builder.if_only(
                    library.same(builder.field(first, "node", "scope"), second),
                    builder.module_builder.return_to(
                        "__body", library.new_list(library.body_record_type("node"), builder.field(first, "node"))
                    ),
                ),
                builder.let("__cursor", builder.record(entry("scope", builder.field(first, "node", "scope")))),
                library.while_(
                    "__loop",
                    library.nonempty(builder.field(builder.use("__cursor"), "scope", "parent")),
                    builder.let("__parent", library.first(builder.field(builder.use("__cursor"), "scope", "parent"))),
                    builder.if_only(
                        library.same(builder.field(builder.use("__parent"), "scope"), second),
                        builder.module_builder.return_to(
                            "__body",
                            library.new_list(
                                library.body_record_type("node"), builder.field(builder.use("__parent"), "node")
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__cursor"), "scope"), builder.field(builder.use("__parent"), "scope")
                    ),
                ),
                builder.module_builder.return_to("__body", library.new_list(library.body_record_type("node"))),
            ),
        ),
    )
    # collect_ports((node, write, role, out)): the node's ports with the role in the pass, and those of the nodes of
    # the scopes nested in it
    library.define_function(
        top,
        "collect_ports",
        builder.tuple(node_type, library.bool_type(), library.int_type(), builder.list_type(port_type)),
        None,
        builder.sequence(
            builder.foreach(
                builder.field(first, "ports"),
                "__port",
                builder.if_only(
                    builder.equal(library.call("role", builder.use("__port"), second), third),
                    builder.push(library.argument_element(3), builder.use("__port")),
                ),
            ),
            builder.foreach(
                library.call("nested", first),
                "__scope",
                builder.foreach(
                    builder.field(builder.use("__scope"), "nodes"),
                    "__node",
                    library.call("collect_ports", builder.use("__node"), second, third, library.argument_element(3)),
                ),
            ),
        ),
    )

    # dependencies((node, write)): the nodes of the node's scope that run before it in the pass
    def push_dependency(node):
        return builder.sequence(
            builder.let("__candidate", node),
            builder.if_only(
                builder.not_(library.same(builder.use("__candidate"), first)),
                builder.sequence(
                    *library.any_(
                        "__duplicate",
                        builder.use("__dependencies"),
                        "__existing",
                        library.same(builder.use("__existing"), builder.use("__candidate")),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__duplicate"), "value")),
                        builder.push(builder.use("__dependencies"), builder.use("__candidate")),
                    ),
                ),
            ),
        )

    library.define_function(
        top,
        "dependencies",
        builder.tuple(node_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let("__scope", builder.field(first, "scope")),
            builder.let("__dependencies", library.new_list(library.body_record_type("node"))),
            builder.if_only(
                library.and_(builder.not_(second), builder.field(first, "serial")),
                builder.foreach(
                    library.call("serial_before", first), "__previous", push_dependency(builder.use("__previous"))
                ),
            ),
            builder.let("__readers", library.new_list(library.body_record_type("port"))),
            library.call("collect_ports", first, second, builder.int_of(ROLE_READER), builder.use("__readers")),
            builder.foreach(
                builder.use("__readers"),
                "__reader",
                builder.foreach(
                    library.call("writers", library.call("net_of", builder.use("__reader")), second),
                    "__writer",
                    builder.foreach(
                        library.call("resolve_to", builder.use("__writer"), builder.use("__scope")),
                        "__dependency",
                        push_dependency(builder.use("__dependency")),
                    ),
                ),
            ),
            # skipped derived writers check against the winning value, so they run after it
            builder.if_only(
                second,
                builder.sequence(
                    builder.let("__writers", library.new_list(library.body_record_type("port"))),
                    library.call("collect_ports", first, second, builder.int_of(ROLE_WRITER), builder.use("__writers")),
                    builder.foreach(
                        builder.use("__writers"),
                        "__port",
                        builder.if_only(
                            builder.field(builder.use("__port"), "derived"),
                            builder.foreach(
                                library.call(
                                    "overriding",
                                    library.call("net_of", builder.use("__port")),
                                    second,
                                    builder.use("__port"),
                                ),
                                "__writer",
                                builder.foreach(
                                    library.call("resolve_to", builder.use("__writer"), builder.use("__scope")),
                                    "__dependency",
                                    push_dependency(builder.use("__dependency")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__dependencies")),
        ),
    )
    # exhaustive(node): exactly one of the node's nested scopes runs on every successful path through it
    library.define_function(
        top,
        "exhaustive",
        node_type,
        library.bool_type(),
        builder.sequence(
            builder.return_(
                match_kind(
                    builder,
                    builder.use("arg"),
                    "__kind",
                    library.false(),
                    entry(
                        "enum_",
                        library.block(
                            "__enum_block",
                            *library.any_(
                                "__has_unit_variant",
                                builder.field(builder.use("arg"), "variants"),
                                "__variant",
                                library.empty(builder.field(builder.use("__variant"), "element")),
                            ),
                            builder.not_(builder.field(builder.use("__has_unit_variant"), "value")),
                        ),
                    ),
                    entry("sized", library.true()),
                    entry("captured", library.true()),
                    entry("at", library.true()),
                    entry("scan_back", library.true()),
                ),
            )
        ),
    )
    # provided_in((writers, scope)): the value is produced in the scope on every path through it: by a writer in
    # it, or in every nested scope of an exhaustive nesting node
    library.define_function(
        top,
        "provided_in",
        builder.tuple(builder.list_type(port_type), scope_type),
        library.bool_type(),
        builder.module_builder.labeled(
            "__body",
            builder.sequence(
                builder.foreach(
                    first,
                    "__writer",
                    builder.if_only(
                        library.same(builder.field(builder.use("__writer"), "node", "scope"), second),
                        builder.module_builder.return_to("__body", library.true()),
                    ),
                ),
                builder.foreach(
                    builder.field(second, "nodes"),
                    "__node",
                    builder.sequence(
                        builder.let("__nested", library.call("nested", builder.use("__node"))),
                        builder.if_only(
                            library.and_(
                                library.nonempty(builder.use("__nested")),
                                library.call("exhaustive", builder.use("__node")),
                            ),
                            builder.sequence(
                                *library.any_(
                                    "__missing",
                                    builder.use("__nested"),
                                    "__scope",
                                    builder.not_(library.call("provided_in", first, builder.use("__scope"))),
                                ),
                                builder.if_only(
                                    builder.not_(builder.field(builder.use("__missing"), "value")),
                                    builder.module_builder.return_to("__body", library.true()),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.return_to("__body", library.false()),
            ),
        ),
    )
    # visit((plan, node, write)): the node appended to `plan.out` after its dependencies (`plan`: {seen,
    # visiting_cell, out, cache}); a cycle panics
    plan_type = library.record_type("plan")
    seen = builder.field(first, "seen")
    library.define_function(
        top,
        "visit",
        builder.tuple(plan_type, node_type, library.bool_type()),
        None,
        builder.module_builder.labeled(
            "__body",
            builder.sequence(
                builder.let("__key", _key(builder, builder.field(second, "uid"))),
                builder.if_only(
                    builder.call_method(seen, "has", builder.use("__key")),
                    builder.module_builder.return_label("__body"),
                ),
                *library.any_(
                    "__cycle",
                    library.first(builder.field(first, "visiting_cell")),
                    "__visiting",
                    library.same(builder.use("__visiting"), second),
                ),
                builder.if_only(
                    builder.field(builder.use("__cycle"), "value"),
                    builder.sequence(
                        builder.let("__ids", library.new_list(library.string_type())),
                        builder.foreach(
                            library.first(builder.field(first, "visiting_cell")),
                            "__visiting",
                            builder.push(builder.use("__ids"), builder.field(builder.use("__visiting"), "id")),
                        ),
                        builder.push(builder.use("__ids"), builder.field(second, "id")),
                        library.panic(
                            builder.string("dependency cycle during "),
                            builder.if_else(third, builder.string_constant("write"), builder.string_constant("read")),
                            builder.string(": "),
                            builder.join(builder.use("__ids"), " -> "),
                        ),
                    ),
                ),
                builder.push(library.first(builder.field(first, "visiting_cell")), second),
                builder.foreach(
                    library.call("plan_dependencies", first, second, third),
                    "__dependency",
                    library.call("visit", first, builder.use("__dependency"), third),
                ),
                # pop: rebuild without the last element (a list keeps its elements)
                builder.let("__visiting_nodes", library.first(builder.field(first, "visiting_cell"))),
                builder.let("__kept", library.new_list(library.body_record_type("node"))),
                library.for_range(
                    "__loop",
                    "__i",
                    builder.module_builder.operator_sub(
                        library.length(builder.use("__visiting_nodes")), builder.int_of(1)
                    ),
                    builder.push(
                        builder.use("__kept"), library.get(builder.use("__visiting_nodes"), builder.use("__i"))
                    ),
                ),
                library.call("plan_reset_visiting", first, builder.use("__kept")),
                builder.call_method(seen, "put", builder.tuple(builder.use("__key"), library.true())),
                builder.push(builder.field(first, "out"), second),
            ),
        ),
    )
    # order((scope, write)): the scope's nodes in the order their code runs in the pass: every node whose
    # dependencies are done as early as possible, then each serial node in stream order (and after each again
    # what became ready), then the rest in creation order
    eager = library.while_(
        "__eager",
        builder.field(builder.use("__progress"), "value"),
        builder.module_builder.set(builder.field(builder.use("__progress"), "value"), library.false()),
        builder.foreach(
            builder.field(first, "nodes"),
            "__node",
            builder.if_only(
                builder.not_(
                    builder.call_method(
                        builder.field(builder.use("__plan"), "seen"),
                        "has",
                        _key(builder, builder.field(builder.use("__node"), "uid")),
                    )
                ),
                builder.sequence(
                    *library.any_(
                        "__waiting",
                        library.call("plan_dependencies", builder.use("__plan"), builder.use("__node"), second),
                        "__dependency",
                        builder.not_(
                            builder.call_method(
                                builder.field(builder.use("__plan"), "seen"),
                                "has",
                                _key(builder, builder.field(builder.use("__dependency"), "uid")),
                            )
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__waiting"), "value")),
                        builder.sequence(
                            library.call("visit", builder.use("__plan"), builder.use("__node"), second),
                            builder.module_builder.set(
                                builder.field(builder.use("__progress"), "value"), library.true()
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    def run_eager():
        return builder.sequence(
            builder.module_builder.set(builder.field(builder.use("__progress"), "value"), library.true()), eager
        )

    library.define_function(
        top,
        "order",
        builder.tuple(scope_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let(
                "__plan",
                library.make(
                    "plan",
                    entry(
                        "seen",
                        builder.map_new(
                            builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
                        ),
                    ),
                    entry(
                        "visiting_cell",
                        library.new_list(
                            library.list_type(library.body_record_type("node")),
                            library.new_list(library.body_record_type("node")),
                        ),
                    ),
                    entry("out", library.new_list(library.body_record_type("node"))),
                    entry(
                        "cache",
                        builder.map_new(
                            builder.module_builder.types_constkey(), library.list_type(library.body_record_type("node"))
                        ),
                    ),
                ),
            ),
            builder.let("__progress", builder.record(entry("value", library.true()))),
            run_eager(),
            builder.foreach(
                builder.field(first, "serial_nodes"),
                "__serial_node",
                builder.sequence(
                    library.call("visit", builder.use("__plan"), builder.use("__serial_node"), second), run_eager()
                ),
            ),
            builder.foreach(
                builder.field(first, "nodes"),
                "__node",
                library.call("visit", builder.use("__plan"), builder.use("__node"), second),
            ),
            builder.return_(builder.field(builder.use("__plan"), "out")),
        ),
    )
    # plan_dependencies((plan, node, write)): dependencies, cached per node
    library.define_function(
        top,
        "plan_dependencies",
        builder.tuple(plan_type, node_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let("__key", _key(builder, builder.field(second, "uid"))),
            builder.if_only(
                builder.not_(builder.call_method(builder.field(first, "cache"), "has", builder.use("__key"))),
                builder.call_method(
                    builder.field(first, "cache"),
                    "put",
                    builder.tuple(builder.use("__key"), library.call("dependencies", second, third)),
                ),
            ),
            builder.return_(builder.call_method(builder.field(first, "cache"), "get", builder.use("__key"))),
        ),
    )
    # plan_reset_visiting((plan, nodes)): the visiting stack's elements replaced by `nodes` (a cell: a list of one list)
    library.define_function(
        top,
        "plan_reset_visiting",
        builder.tuple(plan_type, nodes_type),
        None,
        library.set_at(builder.field(first, "visiting_cell"), builder.int_of(0), second),
    )

    # --- streams ---
    library.define_function(
        top,
        "is_isolated",
        scope_type,
        library.bool_type(),
        builder.sequence(
            builder.return_(
                library.and_(
                    library.nonempty(builder.field(builder.use("arg"), "parent")),
                    builder.field(library.first(builder.field(builder.use("arg"), "parent")), "isolated"),
                )
            )
        ),
    )
    # is_stream_root(scope): its stream is the real one (a top level scope) or an in-memory one of its own (a sized
    # or scanned region), not its parent's
    library.define_function(
        top,
        "is_stream_root",
        scope_type,
        library.bool_type(),
        builder.sequence(
            builder.return_(
                library.or_(
                    library.and_(
                        library.empty(builder.field(builder.use("arg"), "parent")),
                        builder.not_(builder.field(builder.use("arg"), "procedure")),
                    ),
                    library.call("is_isolated", builder.use("arg")),
                )
            )
        ),
    )
    library.define_function(
        top,
        "stream_root",
        scope_type,
        scope_type,
        builder.sequence(
            builder.let("__cursor", builder.record(entry("scope", builder.use("arg")))),
            library.while_(
                "__loop",
                library.and_(
                    builder.not_(library.call("is_stream_root", builder.field(builder.use("__cursor"), "scope"))),
                    library.nonempty(builder.field(builder.use("__cursor"), "scope", "parent")),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__cursor"), "scope"),
                    builder.field(library.first(builder.field(builder.use("__cursor"), "scope", "parent")), "scope"),
                ),
            ),
            builder.return_(builder.field(builder.use("__cursor"), "scope")),
        ),
    )
    for name, test in [
        ("needs_seek", is_kind(builder, library, builder.use("__node"), "at", "scan_back")),
        (
            "seeks_from_end",
            match_kind(
                builder,
                builder.use("__node"),
                "__kind",
                library.false(),
                entry("at", builder.field(builder.use("__kind"), "end")),
                entry("scan_back", library.true()),
            ),
        ),
    ]:
        library.define_function(
            top,
            name,
            scope_type,
            library.bool_type(),
            builder.module_builder.labeled(
                "__body",
                builder.sequence(
                    builder.foreach(
                        builder.field(builder.use("arg"), "nodes"),
                        "__node",
                        builder.sequence(
                            builder.if_only(test, builder.module_builder.return_to("__body", library.true())),
                            builder.foreach(
                                library.call("nested", builder.use("__node")),
                                "__scope",
                                builder.if_only(
                                    library.and_(
                                        builder.not_(library.call("is_isolated", builder.use("__scope"))),
                                        library.call(name, builder.use("__scope")),
                                    ),
                                    builder.module_builder.return_to("__body", library.true()),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.return_to("__body", library.false()),
                ),
            ),
        )

    _validation(builder, library, top)
    _text(builder, library, top)


def _validation(builder, library, top):
    scope_type = library.record_type("scope")
    node_type = library.record_type("node")

    def full_name(port):
        return library.call("port_full_name", port)

    # validate(scope): a top level scope's or procedure's graph has no problem that would make confusing code
    pass_body = builder.sequence(
        builder.let("__writers", library.call("writers", builder.use("__net"), builder.use("__pass"))),
        builder.foreach(
            library.call("readers", builder.use("__net"), builder.use("__pass")),
            "__reader",
            # a range's buffer is written in place by whichever variant runs; nothing consumes the value
            builder.if_only(
                builder.not_(
                    library.and_(
                        library.and_(builder.use("__pass"), builder.use("__in_range")),
                        builder.not_(builder.field(builder.use("__reader"), "input")),
                    )
                ),
                builder.sequence(
                    *library.any_(
                        "__provided",
                        library.call("ancestry", builder.field(builder.use("__reader"), "node", "scope")),
                        "__ancestor",
                        library.call("provided_in", builder.use("__writers"), builder.use("__ancestor")),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__provided"), "value")),
                        builder.sequence(
                            builder.let("__writer_names", library.new_list(library.string_type())),
                            builder.foreach(
                                builder.use("__writers"),
                                "__writer",
                                builder.push(builder.use("__writer_names"), full_name(builder.use("__writer"))),
                            ),
                            library.panic(
                                builder.string("port "),
                                full_name(builder.use("__reader")),
                                builder.string(" reads a value during "),
                                builder.if_else(
                                    builder.use("__pass"),
                                    builder.string_constant("write"),
                                    builder.string_constant("read"),
                                ),
                                builder.string(" but no value is produced on every path that reaches it (producers: "),
                                builder.join(builder.use("__writer_names"), ", "),
                                builder.string(")"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "validate",
        scope_type,
        None,
        builder.sequence(
            builder.foreach(
                library.call("all_nets", builder.use("arg")),
                "__net",
                builder.module_builder.labeled(
                    "__net_check",
                    builder.sequence(
                        *library.any_(
                            "__has_input",
                            builder.field(builder.use("__net"), "ports"),
                            "__port",
                            builder.field(builder.use("__port"), "input"),
                        ),
                        *library.any_(
                            "__has_output",
                            builder.field(builder.use("__net"), "ports"),
                            "__port",
                            builder.not_(builder.field(builder.use("__port"), "input")),
                        ),
                        builder.if_only(
                            library.and_(
                                builder.field(builder.use("__has_input"), "value"),
                                builder.not_(builder.field(builder.use("__has_output"), "value")),
                            ),
                            library.panic(
                                builder.string("input port "),
                                library.call("net_describe", builder.use("__net")),
                                builder.string(" is not connected to anything"),
                            ),
                        ),
                        # an unused output is fine
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__has_input"), "value")),
                            builder.module_builder.return_label("__net_check"),
                        ),
                        builder.if_only(
                            library.empty(builder.field(builder.use("__net"), "type")),
                            library.panic(
                                builder.string("net ["),
                                library.call("net_describe", builder.use("__net")),
                                builder.string("] has no type"),
                            ),
                        ),
                        builder.let(
                            "__in_range",
                            builder.match_of(
                                builder.field(builder.use("__net"), "store"),
                                "__store",
                                library.true(),
                                entry("var", library.false()),
                            ),
                        ),
                        builder.let("__pass", library.false()),
                        pass_body,
                        builder.module_builder.set(builder.use("__pass"), library.true()),
                        pass_body,
                    ),
                ),
            ),
            builder.foreach(
                library.call("all_nodes", builder.use("arg")),
                "__node",
                builder.sequence(
                    library.call("validate_node", builder.use("__node")),
                    builder.if_only(
                        library.and_(
                            builder.field(builder.use("arg"), "procedure"),
                            is_kind(builder, library, builder.use("__node"), "at", "scan_back"),
                        ),
                        library.panic(
                            builder.string("node "),
                            builder.field(builder.use("__node"), "id"),
                            builder.string(" seeks, which isn't supported inside procedures (procedure "),
                            builder.field(builder.use("arg"), "id"),
                            builder.string(")"),
                        ),
                    ),
                ),
            ),
            # every scope has a root
            library.call("root_port", builder.use("arg")),
            builder.foreach(
                library.call("all_nodes", builder.use("arg")),
                "__node",
                builder.foreach(
                    library.call("nested", builder.use("__node")),
                    "__scope",
                    library.call("root_port", builder.use("__scope")),
                ),
            ),
        ),
    )
    # validate_node(node): the node kinds' own checks

    def variant_id(variant):
        return builder.call_method_no_argument(builder.field(variant, "variant"), "id")

    tag_mismatch = library.panic(
        builder.string("enum "),
        builder.field(builder.use("arg"), "id"),
        builder.string(": the tag of variant "),
        builder.call_method_no_argument(builder.field(builder.use("__variant"), "variant"), "name"),
        builder.string(" does not match the tag's type"),
    )
    tag_check = builder.match_of(
        library.call("resolved_type", library.call("port_named", builder.use("arg"), builder.string("tag"))),
        "__tag_type",
        None,
        entry(
            "bytes",
            builder.match_of(
                builder.field(builder.use("__variant"), "tag"),
                "__tag_value",
                tag_mismatch,
                entry(
                    "bytes",
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                library.length(builder.field(builder.use("__tag_value"), "value")),
                                builder.field(builder.use("__tag_type"), "count"),
                            )
                        ),
                        tag_mismatch,
                    ),
                ),
            ),
        ),
        entry(
            "bits",
            builder.match_of(
                builder.field(builder.use("__variant"), "tag"),
                "__tag_value",
                tag_mismatch,
                entry("int", builder.sequence()),
            ),
        ),
        entry(
            "data",
            builder.match_of(
                builder.call_method_no_argument(builder.field(builder.use("__tag_type"), "ref"), "view"),
                "__view",
                tag_mismatch,
                entry(
                    "int",
                    builder.match_of(
                        builder.field(builder.use("__variant"), "tag"),
                        "__tag_value",
                        tag_mismatch,
                        entry("int", builder.sequence()),
                    ),
                ),
                entry(
                    "bool",
                    builder.match_of(
                        builder.field(builder.use("__variant"), "tag"),
                        "__tag_value",
                        tag_mismatch,
                        entry("bool", builder.sequence()),
                    ),
                ),
                entry(
                    "string",
                    builder.match_of(
                        builder.field(builder.use("__variant"), "tag"),
                        "__tag_value",
                        tag_mismatch,
                        entry("str", builder.sequence()),
                    ),
                ),
                entry(
                    "bytes",
                    builder.match_of(
                        builder.field(builder.use("__variant"), "tag"),
                        "__tag_value",
                        tag_mismatch,
                        entry("bytes", builder.sequence()),
                    ),
                ),
            ),
        ),
    )
    payload_check = builder.sequence(
        builder.let(
            "__payload", builder.call_method_no_argument(builder.field(builder.use("__variant"), "variant"), "payload")
        ),
        builder.match_of(
            builder.use("__payload"),
            "__payload_type",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.if_only(
                        library.empty(builder.field(builder.use("__variant"), "element")),
                        library.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__variant"), "variant"), "name"),
                            builder.string(" has a payload but no scope"),
                        ),
                    ),
                    builder.let(
                        "__root_type",
                        library.call(
                            "resolved_type",
                            library.call(
                                "root_port", library.first(builder.field(builder.use("__variant"), "element"))
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.call(
                                    builder.lower(builder.field(builder.use("themodel"), "ref_text")),
                                    library.call("port_type_ref", builder.use("__root_type")),
                                ),
                                builder.call(
                                    builder.lower(builder.field(builder.use("themodel"), "ref_text")),
                                    builder.use("__payload_type"),
                                ),
                            )
                        ),
                        library.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__variant"), "variant"), "name"),
                            builder.string(" carries "),
                            builder.call(
                                builder.lower(builder.field(builder.use("themodel"), "ref_text")),
                                builder.use("__payload_type"),
                            ),
                            builder.string(" but its scope's root is "),
                            library.call("port_type_text", builder.use("__root_type")),
                        ),
                    ),
                ),
            ),
            entry(
                "none",
                builder.if_only(
                    library.nonempty(builder.field(builder.use("__variant"), "element")),
                    library.panic(
                        builder.string("variant "),
                        builder.call_method_no_argument(builder.field(builder.use("__variant"), "variant"), "name"),
                        builder.string(" carries nothing but has a scope"),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "validate_node",
        node_type,
        None,
        match_kind(
            builder,
            builder.use("arg"),
            "__kind",
            builder.sequence(),
            entry(
                "fixed_range",
                # overlapping sub-ranges only in mutually exclusive enum variants
                builder.sequence(
                    builder.let("__sub_ranges", builder.field(builder.use("arg"), "sub_ranges")),
                    library.for_range(
                        "__loop",
                        "__i",
                        library.length(builder.use("__sub_ranges")),
                        builder.let("__first_sub_range", library.get(builder.use("__sub_ranges"), builder.use("__i"))),
                        library.for_range(
                            "__inner_loop",
                            "__j",
                            library.length(builder.use("__sub_ranges")),
                            builder.let(
                                "__second_sub_range", library.get(builder.use("__sub_ranges"), builder.use("__j"))
                            ),
                            builder.if_only(
                                library.and_(
                                    builder.module_builder.operator_gt(builder.use("__j"), builder.use("__i")),
                                    library.and_(
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("__first_sub_range"), "start"),
                                            builder.module_builder.operator_add(
                                                builder.field(builder.use("__second_sub_range"), "start"),
                                                builder.field(builder.use("__second_sub_range"), "length"),
                                            ),
                                        ),
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("__second_sub_range"), "start"),
                                            builder.module_builder.operator_add(
                                                builder.field(builder.use("__first_sub_range"), "start"),
                                                builder.field(builder.use("__first_sub_range"), "length"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.foreach(
                                    library.call(
                                        "readers",
                                        library.call("net_of", builder.field(builder.use("__first_sub_range"), "port")),
                                        library.false(),
                                    ),
                                    "__first_reader",
                                    builder.foreach(
                                        library.call(
                                            "readers",
                                            library.call(
                                                "net_of", builder.field(builder.use("__second_sub_range"), "port")
                                            ),
                                            library.false(),
                                        ),
                                        "__second_reader",
                                        builder.if_only(
                                            builder.not_(
                                                library.call(
                                                    "exclusive",
                                                    builder.field(builder.use("__first_reader"), "node", "scope"),
                                                    builder.field(builder.use("__second_reader"), "node", "scope"),
                                                )
                                            ),
                                            library.panic(
                                                builder.string("range "),
                                                builder.field(builder.use("arg"), "id"),
                                                builder.string(" is used by overlapping ports "),
                                                full_name(builder.field(builder.use("__first_sub_range"), "port")),
                                                builder.string(" (-> "),
                                                full_name(builder.use("__first_reader")),
                                                builder.string(") and "),
                                                full_name(builder.field(builder.use("__second_sub_range"), "port")),
                                                builder.string(" (-> "),
                                                full_name(builder.use("__second_reader")),
                                                builder.string(") which aren't in mutually exclusive enum variants"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "enum_",
                builder.sequence(
                    builder.if_only(
                        library.and_(
                            library.empty(builder.field(builder.use("arg"), "variants")),
                            library.empty(builder.field(builder.use("arg"), "default")),
                        ),
                        library.panic(
                            builder.string("enum "),
                            builder.field(builder.use("arg"), "id"),
                            builder.string(" has no variants"),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("arg"), "default"),
                        "__default",
                        builder.sequence(
                            *library.any_(
                                "__used",
                                builder.field(
                                    library.call(
                                        "net_of",
                                        library.call(
                                            "port_named",
                                            builder.field(builder.use("__default"), "dummy"),
                                            builder.string("output"),
                                        ),
                                    ),
                                    "ports",
                                ),
                                "__port",
                                builder.field(builder.use("__port"), "input"),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__used"), "value")),
                                library.panic(
                                    builder.string("the default variant tag of enum "),
                                    builder.field(builder.use("arg"), "id"),
                                    builder.string(
                                        " (returned by `default`) must be connected to something (e.g. a field of the"
                                        " variant's object) so the tag can be reproduced when writing"
                                    ),
                                ),
                            ),
                            builder.let(
                                "__root_type",
                                library.call(
                                    "resolved_type",
                                    library.call("root_port", builder.field(builder.use("__default"), "element")),
                                ),
                            ),
                            builder.match_of(
                                builder.call_method_no_argument(
                                    builder.field(builder.use("__default"), "variant"), "payload"
                                ),
                                "__payload_type",
                                library.panic(
                                    builder.string("the default variant of enum "),
                                    builder.field(builder.use("arg"), "id"),
                                    builder.string(" must carry a payload"),
                                ),
                                entry("some", builder.sequence()),
                            ),
                        ),
                    ),
                    # the enum covers every variant of its union (a value of an uncovered one could not be written)
                    builder.foreach(
                        builder.call_method_no_argument(builder.field(builder.use("__kind"), "type"), "variants"),
                        "__union_variant",
                        builder.sequence(
                            *library.any_(
                                "__covered",
                                builder.field(builder.use("arg"), "variants"),
                                "__variant",
                                builder.equal(
                                    variant_id(builder.use("__variant")),
                                    builder.call_method_no_argument(builder.use("__union_variant"), "id"),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("arg"), "default"),
                                "__default",
                                builder.if_only(
                                    builder.equal(
                                        variant_id(builder.use("__default")),
                                        builder.call_method_no_argument(builder.use("__union_variant"), "id"),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("__covered"), "value"), library.true()
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__covered"), "value")),
                                library.panic(
                                    builder.string("enum "),
                                    builder.field(builder.use("arg"), "id"),
                                    builder.string(" is missing variant "),
                                    builder.call_method_no_argument(builder.use("__union_variant"), "name"),
                                    builder.string(" of "),
                                    builder.call_method_no_argument(
                                        builder.field(builder.use("__kind"), "type"), "name"
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("arg"), "variants"),
                        "__variant",
                        builder.sequence(tag_check, payload_check),
                    ),
                ),
            ),
            entry(
                "call",
                builder.foreach(
                    builder.field(builder.field(builder.use("__kind"), "procedure"), "parameters"),
                    "__parameter",
                    builder.sequence(
                        *library.any_(
                            "__connected",
                            builder.field(builder.use("arg"), "ports"),
                            "__port",
                            builder.equal(
                                builder.field(builder.use("__port"), "name"),
                                builder.field(builder.use("__parameter"), "name"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__connected"), "value")),
                            library.panic(
                                builder.string("call "),
                                builder.field(builder.use("arg"), "id"),
                                builder.string(" doesn't connect parameter "),
                                builder.field(builder.use("__parameter"), "name"),
                                builder.string(" of procedure "),
                                builder.field(builder.field(builder.use("__kind"), "procedure"), "id"),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "object",
                # every field of the struct is connected (its value could not be made otherwise)
                builder.foreach(
                    builder.call_method_no_argument(builder.field(builder.use("__kind"), "type"), "fields"),
                    "__struct_field",
                    builder.sequence(
                        *library.any_(
                            "__connected",
                            builder.field(builder.use("arg"), "fields"),
                            "__object_field",
                            builder.equal(
                                builder.call_method_no_argument(
                                    builder.field(builder.use("__object_field"), "field"), "id"
                                ),
                                builder.call_method_no_argument(builder.use("__struct_field"), "id"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__connected"), "value")),
                            library.panic(
                                builder.string("object "),
                                builder.field(builder.use("arg"), "id"),
                                builder.string(" doesn't connect field "),
                                builder.call_method_no_argument(builder.use("__struct_field"), "name"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    # validate_schema(schema): every top level scope and procedure validated; procedure ids collide with no top
    # level prefix
    library.define_function(
        top,
        "validate_schema",
        library.record_type("schema"),
        None,
        builder.sequence(
            builder.foreach(
                builder.field(builder.use("arg"), "tops"), "__scope", library.call("validate", builder.use("__scope"))
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procedures"),
                "__scope",
                library.call("validate", builder.use("__scope")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procedures"),
                "__procedure",
                builder.foreach(
                    builder.field(builder.use("arg"), "tops"),
                    "__scope",
                    builder.match_of(
                        builder.field(builder.use("__scope"), "configuration"),
                        "__configuration",
                        None,
                        entry(
                            "some",
                            builder.if_only(
                                builder.equal(
                                    builder.field(builder.use("__configuration"), "prefix"),
                                    builder.field(builder.use("__procedure"), "id"),
                                ),
                                library.panic(
                                    builder.string("procedure id "),
                                    builder.field(builder.use("__procedure"), "id"),
                                    builder.string(" collides with a top level scope prefix"),
                                ),
                            ),
                        ),
                        entry("none", builder.sequence()),
                    ),
                ),
            ),
        ),
    )


def _text(builder, library, top):
    """`schema_text(schema)`: one line per top level scope and procedure, an indented line per node (its id and
    kind), the scopes nested in a node indented below it."""
    tags = [
        "fixed_range",
        "int",
        "align",
        "dynamic_bytes",
        "delimited_bytes",
        "remaining_bytes",
        "varint",
        "array",
        "captured",
        "at",
        "scan_back",
        "enum_",
        "enum_tag",
        "option",
        "sized",
        "call",
        "serial_custom",
        "custom",
        "derive",
        "check",
        "assert_eq",
        "computed",
        "const_",
        "object",
        "root",
        "param",
        "stop",
        "bool_",
        "float_",
        "string_utf8",
    ]
    library.define_function(
        top,
        "scope_text",
        builder.tuple(library.record_type("scope"), library.string_type(), builder.list_type(library.string_type())),
        None,
        builder.sequence(
            builder.push(
                library.argument_element(2),
                builder.concatenate(
                    library.argument_element(1),
                    builder.string("scope "),
                    builder.field(library.argument_element(0), "id"),
                ),
            ),
            builder.foreach(
                builder.field(library.argument_element(0), "nodes"),
                "__node",
                builder.sequence(
                    builder.push(
                        library.argument_element(2),
                        builder.concatenate(
                            library.argument_element(1),
                            builder.string("  "),
                            builder.field(builder.use("__node"), "id"),
                            builder.string(": "),
                            match_kind(
                                builder,
                                builder.use("__node"),
                                "__kind",
                                None,
                                *[entry(tag, builder.string_constant(tag)) for tag in tags],
                            ),
                        ),
                    ),
                    builder.foreach(
                        library.call("nested", builder.use("__node")),
                        "__scope",
                        library.call(
                            "scope_text",
                            builder.use("__scope"),
                            builder.concatenate(library.argument_element(1), builder.string("    ")),
                            library.argument_element(2),
                        ),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "schema_text",
        library.record_type("schema"),
        library.string_type(),
        builder.sequence(
            builder.let("__lines", library.new_list(library.string_type())),
            builder.foreach(
                builder.field(builder.use("arg"), "tops"),
                "__scope",
                library.call("scope_text", builder.use("__scope"), builder.string(""), builder.use("__lines")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procedures"),
                "__scope",
                library.call(
                    "scope_text", builder.use("__scope"), builder.string("procedure "), builder.use("__lines")
                ),
            ),
            builder.return_(builder.join(builder.use("__lines"), "\n")),
        ),
    )


FUNCTIONS += ["plan_dependencies", "plan_reset_visiting"]


def plan_record(builder, library, top):
    """The traversal state record (declared with the others)."""
    library.record(top, "plan")
    library.implement(
        top,
        "plan",
        entry(
            "seen",
            builder.map_type(
                builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
            ),
        ),
        entry("visiting_cell", builder.list_type(builder.list_type(library.record_type("node")))),
        entry("out", builder.list_type(library.record_type("node"))),
        entry(
            "cache",
            builder.map_type(builder.module_builder.types_constkey(), builder.list_type(library.record_type("node"))),
        ),
    )
