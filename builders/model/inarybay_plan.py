"""inarybay.atz, part three: the analysis every target generator shares (the crate's codegen.rs without its code
emission): the nodes and nets of a scope, a node's dependencies in a pass, the order its code runs in, which
streams a scope reads, and the schema's validation. See inarybay.py for the module's description."""

from ..eco_mb import entry
from .inarybay_graph import ROLE_READER, ROLE_WRITER, is_kind, match_kind

FUNCTIONS = [
    "all_nodes",
    "all_nets",
    "serial_before",
    "resolve_to",
    "collect_ports",
    "deps",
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
            builder.let("__out", library.new_list(library.body_record_type("node"))),
            builder.foreach(
                builder.field(builder.use("arg"), "nodes"),
                "__n",
                builder.sequence(
                    builder.push(builder.use("__out"), builder.use("__n")),
                    builder.foreach(
                        library.call("nested", builder.use("__n")),
                        "__s",
                        builder.foreach(
                            library.call("all_nodes", builder.use("__s")),
                            "__m",
                            builder.push(builder.use("__out"), builder.use("__m")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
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
            builder.let("__out", library.new_list(library.body_record_type("net"))),
            builder.foreach(
                library.call("all_nodes", builder.use("arg")),
                "__n",
                builder.foreach(
                    builder.field(builder.use("__n"), "ports"),
                    "__p",
                    builder.sequence(
                        builder.let("__net", library.call("net_of", builder.use("__p"))),
                        builder.let("__k", _key(builder, builder.field(builder.use("__net"), "uid"))),
                        builder.if_only(
                            builder.not_(builder.call_method(builder.use("__seen"), "has", builder.use("__k"))),
                            builder.sequence(
                                builder.call_method(
                                    builder.use("__seen"), "put", builder.tuple(builder.use("__k"), library.true())
                                ),
                                # insert by the first port's creation sequence
                                builder.let(
                                    "__seq",
                                    builder.field(library.first(builder.field(builder.use("__net"), "ports")), "seq"),
                                ),
                                builder.push(builder.use("__out"), builder.use("__net")),
                                builder.let(
                                    "__j",
                                    builder.module_builder.operator_sub(
                                        library.length(builder.use("__out")), builder.int_of(1)
                                    ),
                                ),
                                library.while_(
                                    "__l",
                                    library.and_(
                                        builder.module_builder.operator_gt(builder.use("__j"), builder.int_of(0)),
                                        builder.module_builder.operator_gt(
                                            builder.field(
                                                library.first(
                                                    builder.field(
                                                        library.get(
                                                            builder.use("__out"),
                                                            builder.module_builder.operator_sub(
                                                                builder.use("__j"), builder.int_of(1)
                                                            ),
                                                        ),
                                                        "ports",
                                                    )
                                                ),
                                                "seq",
                                            ),
                                            builder.use("__seq"),
                                        ),
                                    ),
                                    library.set_at(
                                        builder.use("__out"),
                                        builder.use("__j"),
                                        library.get(
                                            builder.use("__out"),
                                            builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.use("__j"),
                                        builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                    ),
                                ),
                                library.set_at(builder.use("__out"), builder.use("__j"), builder.use("__net")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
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
                "__prev",
                builder.record(
                    entry("v", library.new_list(library.body_record_type("node"))), entry("done", library.false())
                ),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "scope", "serial_nodes"),
                "__s",
                builder.if_only(
                    builder.not_(builder.field(builder.use("__prev"), "done")),
                    builder.if_else(
                        library.same(builder.use("__s"), builder.use("arg")),
                        builder.module_builder.set(builder.field(builder.use("__prev"), "done"), library.true()),
                        builder.module_builder.set(
                            builder.field(builder.use("__prev"), "v"),
                            library.new_list(library.body_record_type("node"), builder.use("__s")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("__prev"), "v")),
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
            "m",
            builder.sequence(
                builder.if_only(
                    library.same(builder.field(first, "node", "scope"), second),
                    builder.module_builder.return_to(
                        "m", library.new_list(library.body_record_type("node"), builder.field(first, "node"))
                    ),
                ),
                builder.let("__at", builder.record(entry("s", builder.field(first, "node", "scope")))),
                library.while_(
                    "__l",
                    library.nonempty(builder.field(builder.use("__at"), "s", "parent")),
                    builder.let("__p", library.first(builder.field(builder.use("__at"), "s", "parent"))),
                    builder.if_only(
                        library.same(builder.field(builder.use("__p"), "scope"), second),
                        builder.module_builder.return_to(
                            "m",
                            library.new_list(
                                library.body_record_type("node"), builder.field(builder.use("__p"), "node")
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                    ),
                ),
                builder.module_builder.return_to("m", library.new_list(library.body_record_type("node"))),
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
                "__p",
                builder.if_only(
                    builder.equal(library.call("role", builder.use("__p"), second), third),
                    builder.push(library.argument_element(3), builder.use("__p")),
                ),
            ),
            builder.foreach(
                library.call("nested", first),
                "__s",
                builder.foreach(
                    builder.field(builder.use("__s"), "nodes"),
                    "__n",
                    library.call("collect_ports", builder.use("__n"), second, third, library.argument_element(3)),
                ),
            ),
        ),
    )

    # deps((node, write)): the nodes of the node's scope that run before it in the pass
    def push_dependency(node):
        return builder.sequence(
            builder.let("__c", node),
            builder.if_only(
                builder.not_(library.same(builder.use("__c"), first)),
                builder.sequence(
                    *library.any_(
                        "__dup", builder.use("__out"), "__o", library.same(builder.use("__o"), builder.use("__c"))
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__dup"), "v")),
                        builder.push(builder.use("__out"), builder.use("__c")),
                    ),
                ),
            ),
        )

    library.define_function(
        top,
        "deps",
        builder.tuple(node_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let("__scope", builder.field(first, "scope")),
            builder.let("__out", library.new_list(library.body_record_type("node"))),
            builder.if_only(
                library.and_(builder.not_(second), builder.field(first, "serial")),
                builder.foreach(library.call("serial_before", first), "__prev", push_dependency(builder.use("__prev"))),
            ),
            builder.let("__readers", library.new_list(library.body_record_type("port"))),
            library.call("collect_ports", first, second, builder.int_of(ROLE_READER), builder.use("__readers")),
            builder.foreach(
                builder.use("__readers"),
                "__r",
                builder.foreach(
                    library.call("writers", library.call("net_of", builder.use("__r")), second),
                    "__w",
                    builder.foreach(
                        library.call("resolve_to", builder.use("__w"), builder.use("__scope")),
                        "__d",
                        push_dependency(builder.use("__d")),
                    ),
                ),
            ),
            # skipped derived writers check against the winning value, so they run after it
            builder.if_only(
                second,
                builder.sequence(
                    builder.let("__ws", library.new_list(library.body_record_type("port"))),
                    library.call("collect_ports", first, second, builder.int_of(ROLE_WRITER), builder.use("__ws")),
                    builder.foreach(
                        builder.use("__ws"),
                        "__p",
                        builder.if_only(
                            builder.field(builder.use("__p"), "derived"),
                            builder.foreach(
                                library.call(
                                    "overriding", library.call("net_of", builder.use("__p")), second, builder.use("__p")
                                ),
                                "__w",
                                builder.foreach(
                                    library.call("resolve_to", builder.use("__w"), builder.use("__scope")),
                                    "__d",
                                    push_dependency(builder.use("__d")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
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
                    "__k",
                    library.false(),
                    entry(
                        "enum_",
                        library.block(
                            "__b",
                            *library.any_(
                                "__unit",
                                builder.field(builder.use("arg"), "variants"),
                                "__v",
                                library.empty(builder.field(builder.use("__v"), "element")),
                            ),
                            builder.not_(builder.field(builder.use("__unit"), "v")),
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
            "m",
            builder.sequence(
                builder.foreach(
                    first,
                    "__w",
                    builder.if_only(
                        library.same(builder.field(builder.use("__w"), "node", "scope"), second),
                        builder.module_builder.return_to("m", library.true()),
                    ),
                ),
                builder.foreach(
                    builder.field(second, "nodes"),
                    "__n",
                    builder.sequence(
                        builder.let("__nested", library.call("nested", builder.use("__n"))),
                        builder.if_only(
                            library.and_(
                                library.nonempty(builder.use("__nested")),
                                library.call("exhaustive", builder.use("__n")),
                            ),
                            builder.sequence(
                                *library.any_(
                                    "__miss",
                                    builder.use("__nested"),
                                    "__s",
                                    builder.not_(library.call("provided_in", first, builder.use("__s"))),
                                ),
                                builder.if_only(
                                    builder.not_(builder.field(builder.use("__miss"), "v")),
                                    builder.module_builder.return_to("m", library.true()),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.return_to("m", library.false()),
            ),
        ),
    )
    # visit((st, node, write)): the node appended to `st.out` after its dependencies (`st`: {seen, visiting, out,
    # cache}); a cycle panics
    plan_type = library.record_type("plan")
    seen = builder.field(first, "seen")
    library.define_function(
        top,
        "visit",
        builder.tuple(plan_type, node_type, library.bool_type()),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__k", _key(builder, builder.field(second, "uid"))),
                builder.if_only(
                    builder.call_method(seen, "has", builder.use("__k")), builder.module_builder.return_label("m")
                ),
                *library.any_(
                    "__cyc",
                    library.first(builder.field(first, "visiting_cell")),
                    "__v",
                    library.same(builder.use("__v"), second),
                ),
                builder.if_only(
                    builder.field(builder.use("__cyc"), "v"),
                    builder.sequence(
                        builder.let("__ids", library.new_list(library.string_type())),
                        builder.foreach(
                            library.first(builder.field(first, "visiting_cell")),
                            "__v",
                            builder.push(builder.use("__ids"), builder.field(builder.use("__v"), "id")),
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
                    library.call("plan_deps", first, second, third),
                    "__d",
                    library.call("visit", first, builder.use("__d"), third),
                ),
                # pop: rebuild without the last element (a list keeps its elements)
                builder.let("__vs", library.first(builder.field(first, "visiting_cell"))),
                builder.let("__keep", library.new_list(library.body_record_type("node"))),
                library.for_range(
                    "__l",
                    "__i",
                    builder.module_builder.operator_sub(library.length(builder.use("__vs")), builder.int_of(1)),
                    builder.push(builder.use("__keep"), library.get(builder.use("__vs"), builder.use("__i"))),
                ),
                library.call("plan_reset_visiting", first, builder.use("__keep")),
                builder.call_method(seen, "put", builder.tuple(builder.use("__k"), library.true())),
                builder.push(builder.field(first, "out"), second),
            ),
        ),
    )
    # order((scope, write)): the scope's nodes in the order their code runs in the pass: every node whose
    # dependencies are done as early as possible, then each serial node in stream order (and after each again
    # what became ready), then the rest in creation order
    eager = library.while_(
        "__eager",
        builder.field(builder.use("__prog"), "v"),
        builder.module_builder.set(builder.field(builder.use("__prog"), "v"), library.false()),
        builder.foreach(
            builder.field(first, "nodes"),
            "__n",
            builder.if_only(
                builder.not_(
                    builder.call_method(
                        builder.field(builder.use("__st"), "seen"),
                        "has",
                        _key(builder, builder.field(builder.use("__n"), "uid")),
                    )
                ),
                builder.sequence(
                    *library.any_(
                        "__wait",
                        library.call("plan_deps", builder.use("__st"), builder.use("__n"), second),
                        "__d",
                        builder.not_(
                            builder.call_method(
                                builder.field(builder.use("__st"), "seen"),
                                "has",
                                _key(builder, builder.field(builder.use("__d"), "uid")),
                            )
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__wait"), "v")),
                        builder.sequence(
                            library.call("visit", builder.use("__st"), builder.use("__n"), second),
                            builder.module_builder.set(builder.field(builder.use("__prog"), "v"), library.true()),
                        ),
                    ),
                ),
            ),
        ),
    )

    def run_eager():
        return builder.sequence(
            builder.module_builder.set(builder.field(builder.use("__prog"), "v"), library.true()), eager
        )

    library.define_function(
        top,
        "order",
        builder.tuple(scope_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let(
                "__st",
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
            builder.let("__prog", builder.record(entry("v", library.true()))),
            run_eager(),
            builder.foreach(
                builder.field(first, "serial_nodes"),
                "__s",
                builder.sequence(library.call("visit", builder.use("__st"), builder.use("__s"), second), run_eager()),
            ),
            builder.foreach(
                builder.field(first, "nodes"),
                "__n",
                library.call("visit", builder.use("__st"), builder.use("__n"), second),
            ),
            builder.return_(builder.field(builder.use("__st"), "out")),
        ),
    )
    # plan_deps((st, node, write)): deps, cached per node
    library.define_function(
        top,
        "plan_deps",
        builder.tuple(plan_type, node_type, library.bool_type()),
        nodes_type,
        builder.sequence(
            builder.let("__k", _key(builder, builder.field(second, "uid"))),
            builder.if_only(
                builder.not_(builder.call_method(builder.field(first, "cache"), "has", builder.use("__k"))),
                builder.call_method(
                    builder.field(first, "cache"),
                    "put",
                    builder.tuple(builder.use("__k"), library.call("deps", second, third)),
                ),
            ),
            builder.return_(builder.call_method(builder.field(first, "cache"), "get", builder.use("__k"))),
        ),
    )
    # plan_reset_visiting((st, nodes)): the visiting stack's elements replaced by `nodes` (a cell: a list of one list)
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
            builder.let("__at", builder.record(entry("s", builder.use("arg")))),
            library.while_(
                "__l",
                library.and_(
                    builder.not_(library.call("is_stream_root", builder.field(builder.use("__at"), "s"))),
                    library.nonempty(builder.field(builder.use("__at"), "s", "parent")),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"),
                    builder.field(library.first(builder.field(builder.use("__at"), "s", "parent")), "scope"),
                ),
            ),
            builder.return_(builder.field(builder.use("__at"), "s")),
        ),
    )
    for name, test in [
        ("needs_seek", is_kind(builder, library, builder.use("__n"), "at", "scan_back")),
        (
            "seeks_from_end",
            match_kind(
                builder,
                builder.use("__n"),
                "__k",
                library.false(),
                entry("at", builder.field(builder.use("__k"), "end")),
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
                "m",
                builder.sequence(
                    builder.foreach(
                        builder.field(builder.use("arg"), "nodes"),
                        "__n",
                        builder.sequence(
                            builder.if_only(test, builder.module_builder.return_to("m", library.true())),
                            builder.foreach(
                                library.call("nested", builder.use("__n")),
                                "__s",
                                builder.if_only(
                                    library.and_(
                                        builder.not_(library.call("is_isolated", builder.use("__s"))),
                                        library.call(name, builder.use("__s")),
                                    ),
                                    builder.module_builder.return_to("m", library.true()),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.return_to("m", library.false()),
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
        builder.let("__ws", library.call("writers", builder.use("__net"), builder.use("__pass"))),
        builder.foreach(
            library.call("readers", builder.use("__net"), builder.use("__pass")),
            "__r",
            # a range's buffer is written in place by whichever variant runs; nothing consumes the value
            builder.if_only(
                builder.not_(
                    library.and_(
                        library.and_(builder.use("__pass"), builder.use("__in_range")),
                        builder.not_(builder.field(builder.use("__r"), "input")),
                    )
                ),
                builder.sequence(
                    *library.any_(
                        "__ok",
                        library.call("ancestry", builder.field(builder.use("__r"), "node", "scope")),
                        "__a",
                        library.call("provided_in", builder.use("__ws"), builder.use("__a")),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__ok"), "v")),
                        builder.sequence(
                            builder.let("__wn", library.new_list(library.string_type())),
                            builder.foreach(
                                builder.use("__ws"),
                                "__w",
                                builder.push(builder.use("__wn"), full_name(builder.use("__w"))),
                            ),
                            library.panic(
                                builder.string("port "),
                                full_name(builder.use("__r")),
                                builder.string(" reads a value during "),
                                builder.if_else(
                                    builder.use("__pass"),
                                    builder.string_constant("write"),
                                    builder.string_constant("read"),
                                ),
                                builder.string(" but no value is produced on every path that reaches it (producers: "),
                                builder.join(builder.use("__wn"), ", "),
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
                    "__n",
                    builder.sequence(
                        *library.any_(
                            "__hi",
                            builder.field(builder.use("__net"), "ports"),
                            "__p",
                            builder.field(builder.use("__p"), "input"),
                        ),
                        *library.any_(
                            "__ho",
                            builder.field(builder.use("__net"), "ports"),
                            "__p",
                            builder.not_(builder.field(builder.use("__p"), "input")),
                        ),
                        builder.if_only(
                            library.and_(
                                builder.field(builder.use("__hi"), "v"),
                                builder.not_(builder.field(builder.use("__ho"), "v")),
                            ),
                            library.panic(
                                builder.string("input port "),
                                library.call("net_describe", builder.use("__net")),
                                builder.string(" is not connected to anything"),
                            ),
                        ),
                        # an unused output is fine
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__hi"), "v")),
                            builder.module_builder.return_label("__n"),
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
                                "__s",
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
                "__n",
                builder.sequence(
                    library.call("validate_node", builder.use("__n")),
                    builder.if_only(
                        library.and_(
                            builder.field(builder.use("arg"), "procedure"),
                            is_kind(builder, library, builder.use("__n"), "at", "scan_back"),
                        ),
                        library.panic(
                            builder.string("node "),
                            builder.field(builder.use("__n"), "id"),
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
                "__n",
                builder.foreach(
                    library.call("nested", builder.use("__n")), "__s", library.call("root_port", builder.use("__s"))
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
        builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
        builder.string(" does not match the tag's type"),
    )
    tag_check = builder.match_of(
        library.call("resolved_type", library.call("port_named", builder.use("arg"), builder.string("tag"))),
        "__tt",
        None,
        entry(
            "bytes",
            builder.match_of(
                builder.field(builder.use("__v"), "tag"),
                "__tv",
                tag_mismatch,
                entry(
                    "bytes",
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                library.length(builder.field(builder.use("__tv"), "v")),
                                builder.field(builder.use("__tt"), "n"),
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
                builder.field(builder.use("__v"), "tag"), "__tv", tag_mismatch, entry("int", builder.sequence())
            ),
        ),
        entry(
            "data",
            builder.match_of(
                builder.call_method_no_argument(builder.field(builder.use("__tt"), "ref"), "view"),
                "__rv",
                tag_mismatch,
                entry(
                    "int",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", tag_mismatch, entry("int", builder.sequence())
                    ),
                ),
                entry(
                    "bool",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"),
                        "__tv",
                        tag_mismatch,
                        entry("bool", builder.sequence()),
                    ),
                ),
                entry(
                    "string",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", tag_mismatch, entry("str", builder.sequence())
                    ),
                ),
                entry(
                    "bytes",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"),
                        "__tv",
                        tag_mismatch,
                        entry("bytes", builder.sequence()),
                    ),
                ),
            ),
        ),
    )
    payload_check = builder.sequence(
        builder.let("__pl", builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "payload")),
        builder.match_of(
            builder.use("__pl"),
            "__pr",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.if_only(
                        library.empty(builder.field(builder.use("__v"), "element")),
                        library.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
                            builder.string(" has a payload but no scope"),
                        ),
                    ),
                    builder.let(
                        "__rt",
                        library.call(
                            "resolved_type",
                            library.call("root_port", library.first(builder.field(builder.use("__v"), "element"))),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.call(
                                    builder.lower(builder.field(builder.use("tm"), "ref_text")),
                                    library.call("ptype_ref", builder.use("__rt")),
                                ),
                                builder.call(
                                    builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("__pr")
                                ),
                            )
                        ),
                        library.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
                            builder.string(" carries "),
                            builder.call(
                                builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("__pr")
                            ),
                            builder.string(" but its scope's root is "),
                            library.call("ptype_text", builder.use("__rt")),
                        ),
                    ),
                ),
            ),
            entry(
                "none",
                builder.if_only(
                    library.nonempty(builder.field(builder.use("__v"), "element")),
                    library.panic(
                        builder.string("variant "),
                        builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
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
            "__k",
            builder.sequence(),
            entry(
                "fixed_range",
                # overlapping sub-ranges only in mutually exclusive enum variants
                builder.sequence(
                    builder.let("__subs", builder.field(builder.use("arg"), "subs")),
                    library.for_range(
                        "__l",
                        "__i",
                        library.length(builder.use("__subs")),
                        builder.let("__a", library.get(builder.use("__subs"), builder.use("__i"))),
                        library.for_range(
                            "__l2",
                            "__j",
                            library.length(builder.use("__subs")),
                            builder.let("__b", library.get(builder.use("__subs"), builder.use("__j"))),
                            builder.if_only(
                                library.and_(
                                    builder.module_builder.operator_gt(builder.use("__j"), builder.use("__i")),
                                    library.and_(
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("__a"), "start"),
                                            builder.module_builder.operator_add(
                                                builder.field(builder.use("__b"), "start"),
                                                builder.field(builder.use("__b"), "len"),
                                            ),
                                        ),
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("__b"), "start"),
                                            builder.module_builder.operator_add(
                                                builder.field(builder.use("__a"), "start"),
                                                builder.field(builder.use("__a"), "len"),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.foreach(
                                    library.call(
                                        "readers",
                                        library.call("net_of", builder.field(builder.use("__a"), "port")),
                                        library.false(),
                                    ),
                                    "__ar",
                                    builder.foreach(
                                        library.call(
                                            "readers",
                                            library.call("net_of", builder.field(builder.use("__b"), "port")),
                                            library.false(),
                                        ),
                                        "__br",
                                        builder.if_only(
                                            builder.not_(
                                                library.call(
                                                    "exclusive",
                                                    builder.field(builder.use("__ar"), "node", "scope"),
                                                    builder.field(builder.use("__br"), "node", "scope"),
                                                )
                                            ),
                                            library.panic(
                                                builder.string("range "),
                                                builder.field(builder.use("arg"), "id"),
                                                builder.string(" is used by overlapping ports "),
                                                full_name(builder.field(builder.use("__a"), "port")),
                                                builder.string(" (-> "),
                                                full_name(builder.use("__ar")),
                                                builder.string(") and "),
                                                full_name(builder.field(builder.use("__b"), "port")),
                                                builder.string(" (-> "),
                                                full_name(builder.use("__br")),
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
                        "__d",
                        builder.sequence(
                            *library.any_(
                                "__used",
                                builder.field(
                                    library.call(
                                        "net_of",
                                        library.call(
                                            "port_named",
                                            builder.field(builder.use("__d"), "dummy"),
                                            builder.string("output"),
                                        ),
                                    ),
                                    "ports",
                                ),
                                "__p",
                                builder.field(builder.use("__p"), "input"),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__used"), "v")),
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
                                "__rt",
                                library.call(
                                    "resolved_type",
                                    library.call("root_port", builder.field(builder.use("__d"), "element")),
                                ),
                            ),
                            builder.match_of(
                                builder.call_method_no_argument(
                                    builder.field(builder.use("__d"), "variant"), "payload"
                                ),
                                "__pr",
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
                        builder.call_method_no_argument(builder.field(builder.use("__k"), "type"), "variants"),
                        "__hv",
                        builder.sequence(
                            *library.any_(
                                "__cv",
                                builder.field(builder.use("arg"), "variants"),
                                "__x",
                                builder.equal(
                                    variant_id(builder.use("__x")),
                                    builder.call_method_no_argument(builder.use("__hv"), "id"),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("arg"), "default"),
                                "__x",
                                builder.if_only(
                                    builder.equal(
                                        variant_id(builder.use("__x")),
                                        builder.call_method_no_argument(builder.use("__hv"), "id"),
                                    ),
                                    builder.module_builder.set(builder.field(builder.use("__cv"), "v"), library.true()),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__cv"), "v")),
                                library.panic(
                                    builder.string("enum "),
                                    builder.field(builder.use("arg"), "id"),
                                    builder.string(" is missing variant "),
                                    builder.call_method_no_argument(builder.use("__hv"), "name"),
                                    builder.string(" of "),
                                    builder.call_method_no_argument(builder.field(builder.use("__k"), "type"), "name"),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("arg"), "variants"),
                        "__v",
                        builder.sequence(tag_check, payload_check),
                    ),
                ),
            ),
            entry(
                "call",
                builder.foreach(
                    builder.field(builder.field(builder.use("__k"), "procedure"), "params"),
                    "__pp",
                    builder.sequence(
                        *library.any_(
                            "__has",
                            builder.field(builder.use("arg"), "ports"),
                            "__p",
                            builder.equal(
                                builder.field(builder.use("__p"), "name"), builder.field(builder.use("__pp"), "name")
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__has"), "v")),
                            library.panic(
                                builder.string("call "),
                                builder.field(builder.use("arg"), "id"),
                                builder.string(" doesn't connect parameter "),
                                builder.field(builder.use("__pp"), "name"),
                                builder.string(" of procedure "),
                                builder.field(builder.field(builder.use("__k"), "procedure"), "id"),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "object",
                # every field of the struct is connected (its value could not be made otherwise)
                builder.foreach(
                    builder.call_method_no_argument(builder.field(builder.use("__k"), "type"), "fields"),
                    "__f",
                    builder.sequence(
                        *library.any_(
                            "__has",
                            builder.field(builder.use("arg"), "fields"),
                            "__x",
                            builder.equal(
                                builder.call_method_no_argument(builder.field(builder.use("__x"), "field"), "id"),
                                builder.call_method_no_argument(builder.use("__f"), "id"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__has"), "v")),
                            library.panic(
                                builder.string("object "),
                                builder.field(builder.use("arg"), "id"),
                                builder.string(" doesn't connect field "),
                                builder.call_method_no_argument(builder.use("__f"), "name"),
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
                builder.field(builder.use("arg"), "tops"), "__s", library.call("validate", builder.use("__s"))
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procs"), "__s", library.call("validate", builder.use("__s"))
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procs"),
                "__pr",
                builder.foreach(
                    builder.field(builder.use("arg"), "tops"),
                    "__s",
                    builder.match_of(
                        builder.field(builder.use("__s"), "config"),
                        "__c",
                        None,
                        entry(
                            "some",
                            builder.if_only(
                                builder.equal(
                                    builder.field(builder.use("__c"), "prefix"),
                                    builder.field(builder.use("__pr"), "id"),
                                ),
                                library.panic(
                                    builder.string("procedure id "),
                                    builder.field(builder.use("__pr"), "id"),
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
                "__n",
                builder.sequence(
                    builder.push(
                        library.argument_element(2),
                        builder.concatenate(
                            library.argument_element(1),
                            builder.string("  "),
                            builder.field(builder.use("__n"), "id"),
                            builder.string(": "),
                            match_kind(
                                builder,
                                builder.use("__n"),
                                "__k",
                                None,
                                *[entry(tag, builder.string_constant(tag)) for tag in tags],
                            ),
                        ),
                    ),
                    builder.foreach(
                        library.call("nested", builder.use("__n")),
                        "__s",
                        library.call(
                            "scope_text",
                            builder.use("__s"),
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
                "__s",
                library.call("scope_text", builder.use("__s"), builder.string(""), builder.use("__lines")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procs"),
                "__s",
                library.call("scope_text", builder.use("__s"), builder.string("procedure "), builder.use("__lines")),
            ),
            builder.return_(builder.join(builder.use("__lines"), "\n")),
        ),
    )


FUNCTIONS += ["plan_deps", "plan_reset_visiting"]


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
