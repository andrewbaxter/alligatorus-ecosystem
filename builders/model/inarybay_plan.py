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


def functions(builder, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    port_t = L.T("port")
    net_t = L.T("net")
    a0, a1, a2 = L.argn(0), L.argn(1), L.argn(2)
    nodes_t = builder.list_type(node_t)

    # all_nodes(scope): the scope's nodes and those of the scopes nested in them (not entering procedures)
    L.func(
        top,
        "all_nodes",
        scope_t,
        nodes_t,
        builder.sequence(
            builder.let("__out", L.new_list(L.rt("node"))),
            builder.foreach(
                builder.field(builder.use("arg"), "nodes"),
                "__n",
                builder.sequence(
                    builder.push(builder.use("__out"), builder.use("__n")),
                    builder.foreach(
                        L.call("nested", builder.use("__n")),
                        "__s",
                        builder.foreach(
                            L.call("all_nodes", builder.use("__s")),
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
    L.func(
        top,
        "all_nets",
        scope_t,
        builder.list_type(net_t),
        builder.sequence(
            builder.let(
                "__seen",
                builder.map_new(
                    builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
                ),
            ),
            builder.let("__out", L.new_list(L.rt("net"))),
            builder.foreach(
                L.call("all_nodes", builder.use("arg")),
                "__n",
                builder.foreach(
                    builder.field(builder.use("__n"), "ports"),
                    "__p",
                    builder.sequence(
                        builder.let("__net", L.call("net_of", builder.use("__p"))),
                        builder.let("__k", _key(builder, builder.field(builder.use("__net"), "uid"))),
                        builder.if_only(
                            builder.not_(builder.call_method(builder.use("__seen"), "has", builder.use("__k"))),
                            builder.sequence(
                                builder.call_method(
                                    builder.use("__seen"), "put", builder.tuple(builder.use("__k"), L.true())
                                ),
                                # insert by the first port's creation sequence
                                builder.let(
                                    "__seq", builder.field(L.first(builder.field(builder.use("__net"), "ports")), "seq")
                                ),
                                builder.push(builder.use("__out"), builder.use("__net")),
                                builder.let(
                                    "__j",
                                    builder.module_builder.operator_sub(
                                        L.length(builder.use("__out")), builder.int_of(1)
                                    ),
                                ),
                                L.while_(
                                    "__l",
                                    L.and_(
                                        builder.module_builder.operator_gt(builder.use("__j"), builder.int_of(0)),
                                        builder.module_builder.operator_gt(
                                            builder.field(
                                                L.first(
                                                    builder.field(
                                                        L.get(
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
                                    L.set_at(
                                        builder.use("__out"),
                                        builder.use("__j"),
                                        L.get(
                                            builder.use("__out"),
                                            builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.use("__j"),
                                        builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                    ),
                                ),
                                L.set_at(builder.use("__out"), builder.use("__j"), builder.use("__net")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # serial_before(node): the serial node before it in its scope, if any
    L.func(
        top,
        "serial_before",
        node_t,
        nodes_t,
        builder.sequence(
            builder.let("__prev", builder.record(entry("v", L.new_list(L.rt("node"))), entry("done", L.false()))),
            builder.foreach(
                builder.field(builder.use("arg"), "scope", "serial_nodes"),
                "__s",
                builder.if_only(
                    builder.not_(builder.field(builder.use("__prev"), "done")),
                    builder.if_else(
                        L.same(builder.use("__s"), builder.use("arg")),
                        builder.module_builder.set(builder.field(builder.use("__prev"), "done"), L.true()),
                        builder.module_builder.set(
                            builder.field(builder.use("__prev"), "v"), L.new_list(L.rt("node"), builder.use("__s"))
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("__prev"), "v")),
        ),
    )
    # resolve_to((port, scope)): the node of `scope` that must run for the port's node to have run: the node itself,
    # the nesting node of the scope it is nested in, or none when it is outside the scope
    L.func(
        top,
        "resolve_to",
        builder.tuple(port_t, scope_t),
        nodes_t,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    L.same(builder.field(a0, "node", "scope"), a1),
                    builder.module_builder.return_to("m", L.new_list(L.rt("node"), builder.field(a0, "node"))),
                ),
                builder.let("__at", builder.record(entry("s", builder.field(a0, "node", "scope")))),
                L.while_(
                    "__l",
                    L.nonempty(builder.field(builder.use("__at"), "s", "parent")),
                    builder.let("__p", L.first(builder.field(builder.use("__at"), "s", "parent"))),
                    builder.if_only(
                        L.same(builder.field(builder.use("__p"), "scope"), a1),
                        builder.module_builder.return_to(
                            "m", L.new_list(L.rt("node"), builder.field(builder.use("__p"), "node"))
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                    ),
                ),
                builder.module_builder.return_to("m", L.new_list(L.rt("node"))),
            ),
        ),
    )
    # collect_ports((node, write, role, out)): the node's ports with the role in the pass, and those of the nodes of
    # the scopes nested in it
    L.func(
        top,
        "collect_ports",
        builder.tuple(node_t, L.bool_t(), L.int_t(), builder.list_type(port_t)),
        None,
        builder.sequence(
            builder.foreach(
                builder.field(a0, "ports"),
                "__p",
                builder.if_only(
                    builder.equal(L.call("role", builder.use("__p"), a1), a2),
                    builder.push(L.argn(3), builder.use("__p")),
                ),
            ),
            builder.foreach(
                L.call("nested", a0),
                "__s",
                builder.foreach(
                    builder.field(builder.use("__s"), "nodes"),
                    "__n",
                    L.call("collect_ports", builder.use("__n"), a1, a2, L.argn(3)),
                ),
            ),
        ),
    )
    # deps((node, write)): the nodes of the node's scope that run before it in the pass
    push = lambda n: builder.sequence(  # noqa: E731
        builder.let("__c", n),
        builder.if_only(
            builder.not_(L.same(builder.use("__c"), a0)),
            builder.sequence(
                *L.any_("__dup", builder.use("__out"), "__o", L.same(builder.use("__o"), builder.use("__c"))),
                builder.if_only(
                    builder.not_(builder.field(builder.use("__dup"), "v")),
                    builder.push(builder.use("__out"), builder.use("__c")),
                ),
            ),
        ),
    )
    L.func(
        top,
        "deps",
        builder.tuple(node_t, L.bool_t()),
        nodes_t,
        builder.sequence(
            builder.let("__scope", builder.field(a0, "scope")),
            builder.let("__out", L.new_list(L.rt("node"))),
            builder.if_only(
                L.and_(builder.not_(a1), builder.field(a0, "serial")),
                builder.foreach(L.call("serial_before", a0), "__prev", push(builder.use("__prev"))),
            ),
            builder.let("__readers", L.new_list(L.rt("port"))),
            L.call("collect_ports", a0, a1, builder.int_of(ROLE_READER), builder.use("__readers")),
            builder.foreach(
                builder.use("__readers"),
                "__r",
                builder.foreach(
                    L.call("writers", L.call("net_of", builder.use("__r")), a1),
                    "__w",
                    builder.foreach(
                        L.call("resolve_to", builder.use("__w"), builder.use("__scope")),
                        "__d",
                        push(builder.use("__d")),
                    ),
                ),
            ),
            # skipped derived writers check against the winning value, so they run after it
            builder.if_only(
                a1,
                builder.sequence(
                    builder.let("__ws", L.new_list(L.rt("port"))),
                    L.call("collect_ports", a0, a1, builder.int_of(ROLE_WRITER), builder.use("__ws")),
                    builder.foreach(
                        builder.use("__ws"),
                        "__p",
                        builder.if_only(
                            builder.field(builder.use("__p"), "derived"),
                            builder.foreach(
                                L.call("overriding", L.call("net_of", builder.use("__p")), a1, builder.use("__p")),
                                "__w",
                                builder.foreach(
                                    L.call("resolve_to", builder.use("__w"), builder.use("__scope")),
                                    "__d",
                                    push(builder.use("__d")),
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
    L.func(
        top,
        "exhaustive",
        node_t,
        L.bool_t(),
        builder.sequence(
            builder.return_(
                match_kind(
                    builder,
                    builder.use("arg"),
                    "__k",
                    L.false(),
                    entry(
                        "enum_",
                        L.block(
                            "__b",
                            *L.any_(
                                "__unit",
                                builder.field(builder.use("arg"), "variants"),
                                "__v",
                                L.empty(builder.field(builder.use("__v"), "element")),
                            ),
                            builder.not_(builder.field(builder.use("__unit"), "v")),
                        ),
                    ),
                    entry("sized", L.true()),
                    entry("captured", L.true()),
                    entry("at", L.true()),
                    entry("scan_back", L.true()),
                ),
            )
        ),
    )
    # provided_in((writers, scope)): the value is produced in the scope on every path through it: by a writer in
    # it, or in every nested scope of an exhaustive nesting node
    L.func(
        top,
        "provided_in",
        builder.tuple(builder.list_type(port_t), scope_t),
        L.bool_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.foreach(
                    a0,
                    "__w",
                    builder.if_only(
                        L.same(builder.field(builder.use("__w"), "node", "scope"), a1),
                        builder.module_builder.return_to("m", L.true()),
                    ),
                ),
                builder.foreach(
                    builder.field(a1, "nodes"),
                    "__n",
                    builder.sequence(
                        builder.let("__nested", L.call("nested", builder.use("__n"))),
                        builder.if_only(
                            L.and_(L.nonempty(builder.use("__nested")), L.call("exhaustive", builder.use("__n"))),
                            builder.sequence(
                                *L.any_(
                                    "__miss",
                                    builder.use("__nested"),
                                    "__s",
                                    builder.not_(L.call("provided_in", a0, builder.use("__s"))),
                                ),
                                builder.if_only(
                                    builder.not_(builder.field(builder.use("__miss"), "v")),
                                    builder.module_builder.return_to("m", L.true()),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.return_to("m", L.false()),
            ),
        ),
    )
    # visit((st, node, write)): the node appended to `st.out` after its dependencies (`st`: {seen, visiting, out,
    # cache}); a cycle panics
    st_t = L.T("plan")
    seen = builder.field(a0, "seen")
    L.func(
        top,
        "visit",
        builder.tuple(st_t, node_t, L.bool_t()),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__k", _key(builder, builder.field(a1, "uid"))),
                builder.if_only(
                    builder.call_method(seen, "has", builder.use("__k")), builder.module_builder.return_label("m")
                ),
                *L.any_("__cyc", L.first(builder.field(a0, "visiting_cell")), "__v", L.same(builder.use("__v"), a1)),
                builder.if_only(
                    builder.field(builder.use("__cyc"), "v"),
                    builder.sequence(
                        builder.let("__ids", L.new_list(L.str_t())),
                        builder.foreach(
                            L.first(builder.field(a0, "visiting_cell")),
                            "__v",
                            builder.push(builder.use("__ids"), builder.field(builder.use("__v"), "id")),
                        ),
                        builder.push(builder.use("__ids"), builder.field(a1, "id")),
                        L.panic(
                            builder.string("dependency cycle during "),
                            builder.if_else(a2, builder.string_constant("write"), builder.string_constant("read")),
                            builder.string(": "),
                            builder.join(builder.use("__ids"), " -> "),
                        ),
                    ),
                ),
                builder.push(L.first(builder.field(a0, "visiting_cell")), a1),
                builder.foreach(L.call("plan_deps", a0, a1, a2), "__d", L.call("visit", a0, builder.use("__d"), a2)),
                # pop: rebuild without the last element (a list keeps its elements)
                builder.let("__vs", L.first(builder.field(a0, "visiting_cell"))),
                builder.let("__keep", L.new_list(L.rt("node"))),
                L.for_range(
                    "__l",
                    "__i",
                    builder.module_builder.operator_sub(L.length(builder.use("__vs")), builder.int_of(1)),
                    builder.push(builder.use("__keep"), L.get(builder.use("__vs"), builder.use("__i"))),
                ),
                L.call("plan_reset_visiting", a0, builder.use("__keep")),
                builder.call_method(seen, "put", builder.tuple(builder.use("__k"), L.true())),
                builder.push(builder.field(a0, "out"), a1),
            ),
        ),
    )
    # order((scope, write)): the scope's nodes in the order their code runs in the pass: every node whose
    # dependencies are done as early as possible, then each serial node in stream order (and after each again
    # what became ready), then the rest in creation order
    eager = L.while_(
        "__eager",
        builder.field(builder.use("__prog"), "v"),
        builder.module_builder.set(builder.field(builder.use("__prog"), "v"), L.false()),
        builder.foreach(
            builder.field(a0, "nodes"),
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
                    *L.any_(
                        "__wait",
                        L.call("plan_deps", builder.use("__st"), builder.use("__n"), a1),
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
                            L.call("visit", builder.use("__st"), builder.use("__n"), a1),
                            builder.module_builder.set(builder.field(builder.use("__prog"), "v"), L.true()),
                        ),
                    ),
                ),
            ),
        ),
    )

    def run_eager():
        return builder.sequence(builder.module_builder.set(builder.field(builder.use("__prog"), "v"), L.true()), eager)

    L.func(
        top,
        "order",
        builder.tuple(scope_t, L.bool_t()),
        nodes_t,
        builder.sequence(
            builder.let(
                "__st",
                L.mk(
                    "plan",
                    entry(
                        "seen",
                        builder.map_new(
                            builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
                        ),
                    ),
                    entry("visiting_cell", L.new_list(L.list_t(L.rt("node")), L.new_list(L.rt("node")))),
                    entry("out", L.new_list(L.rt("node"))),
                    entry("cache", builder.map_new(builder.module_builder.types_constkey(), L.list_t(L.rt("node")))),
                ),
            ),
            builder.let("__prog", builder.record(entry("v", L.true()))),
            run_eager(),
            builder.foreach(
                builder.field(a0, "serial_nodes"),
                "__s",
                builder.sequence(L.call("visit", builder.use("__st"), builder.use("__s"), a1), run_eager()),
            ),
            builder.foreach(
                builder.field(a0, "nodes"), "__n", L.call("visit", builder.use("__st"), builder.use("__n"), a1)
            ),
            builder.return_(builder.field(builder.use("__st"), "out")),
        ),
    )
    # plan_deps((st, node, write)): deps, cached per node
    L.func(
        top,
        "plan_deps",
        builder.tuple(st_t, node_t, L.bool_t()),
        nodes_t,
        builder.sequence(
            builder.let("__k", _key(builder, builder.field(a1, "uid"))),
            builder.if_only(
                builder.not_(builder.call_method(builder.field(a0, "cache"), "has", builder.use("__k"))),
                builder.call_method(
                    builder.field(a0, "cache"), "put", builder.tuple(builder.use("__k"), L.call("deps", a1, a2))
                ),
            ),
            builder.return_(builder.call_method(builder.field(a0, "cache"), "get", builder.use("__k"))),
        ),
    )
    # plan_reset_visiting((st, nodes)): the visiting stack's elements replaced by `nodes` (a cell: a list of one list)
    L.func(
        top,
        "plan_reset_visiting",
        builder.tuple(st_t, nodes_t),
        None,
        L.set_at(builder.field(a0, "visiting_cell"), builder.int_of(0), a1),
    )

    # --- streams ---
    L.func(
        top,
        "is_isolated",
        scope_t,
        L.bool_t(),
        builder.sequence(
            builder.return_(
                L.and_(
                    L.nonempty(builder.field(builder.use("arg"), "parent")),
                    builder.field(L.first(builder.field(builder.use("arg"), "parent")), "isolated"),
                )
            )
        ),
    )
    # is_stream_root(scope): its stream is the real one (a top level scope) or an in-memory one of its own (a sized
    # or scanned region), not its parent's
    L.func(
        top,
        "is_stream_root",
        scope_t,
        L.bool_t(),
        builder.sequence(
            builder.return_(
                L.or_(
                    L.and_(
                        L.empty(builder.field(builder.use("arg"), "parent")),
                        builder.not_(builder.field(builder.use("arg"), "procedure")),
                    ),
                    L.call("is_isolated", builder.use("arg")),
                )
            )
        ),
    )
    L.func(
        top,
        "stream_root",
        scope_t,
        scope_t,
        builder.sequence(
            builder.let("__at", builder.record(entry("s", builder.use("arg")))),
            L.while_(
                "__l",
                L.and_(
                    builder.not_(L.call("is_stream_root", builder.field(builder.use("__at"), "s"))),
                    L.nonempty(builder.field(builder.use("__at"), "s", "parent")),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"),
                    builder.field(L.first(builder.field(builder.use("__at"), "s", "parent")), "scope"),
                ),
            ),
            builder.return_(builder.field(builder.use("__at"), "s")),
        ),
    )
    for name, test in [
        ("needs_seek", is_kind(builder, L, builder.use("__n"), "at", "scan_back")),
        (
            "seeks_from_end",
            match_kind(
                builder,
                builder.use("__n"),
                "__k",
                L.false(),
                entry("at", builder.field(builder.use("__k"), "end")),
                entry("scan_back", L.true()),
            ),
        ),
    ]:
        L.func(
            top,
            name,
            scope_t,
            L.bool_t(),
            builder.module_builder.labeled(
                "m",
                builder.sequence(
                    builder.foreach(
                        builder.field(builder.use("arg"), "nodes"),
                        "__n",
                        builder.sequence(
                            builder.if_only(test, builder.module_builder.return_to("m", L.true())),
                            builder.foreach(
                                L.call("nested", builder.use("__n")),
                                "__s",
                                builder.if_only(
                                    L.and_(
                                        builder.not_(L.call("is_isolated", builder.use("__s"))),
                                        L.call(name, builder.use("__s")),
                                    ),
                                    builder.module_builder.return_to("m", L.true()),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.return_to("m", L.false()),
                ),
            ),
        )

    _validation(builder, L, top)
    _text(builder, L, top)


def _validation(builder, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    name = lambda x: L.call("port_full_name", x)  # noqa: E731
    # validate(scope): a top level scope's or procedure's graph has no problem that would make confusing code
    pass_body = builder.sequence(
        builder.let("__ws", L.call("writers", builder.use("__net"), builder.use("__pass"))),
        builder.foreach(
            L.call("readers", builder.use("__net"), builder.use("__pass")),
            "__r",
            # a range's buffer is written in place by whichever variant runs; nothing consumes the value
            builder.if_only(
                builder.not_(
                    L.and_(
                        L.and_(builder.use("__pass"), builder.use("__in_range")),
                        builder.not_(builder.field(builder.use("__r"), "input")),
                    )
                ),
                builder.sequence(
                    *L.any_(
                        "__ok",
                        L.call("ancestry", builder.field(builder.use("__r"), "node", "scope")),
                        "__a",
                        L.call("provided_in", builder.use("__ws"), builder.use("__a")),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__ok"), "v")),
                        builder.sequence(
                            builder.let("__wn", L.new_list(L.str_t())),
                            builder.foreach(
                                builder.use("__ws"), "__w", builder.push(builder.use("__wn"), name(builder.use("__w")))
                            ),
                            L.panic(
                                builder.string("port "),
                                name(builder.use("__r")),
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
    L.func(
        top,
        "validate",
        scope_t,
        None,
        builder.sequence(
            builder.foreach(
                L.call("all_nets", builder.use("arg")),
                "__net",
                builder.module_builder.labeled(
                    "__n",
                    builder.sequence(
                        *L.any_(
                            "__hi",
                            builder.field(builder.use("__net"), "ports"),
                            "__p",
                            builder.field(builder.use("__p"), "input"),
                        ),
                        *L.any_(
                            "__ho",
                            builder.field(builder.use("__net"), "ports"),
                            "__p",
                            builder.not_(builder.field(builder.use("__p"), "input")),
                        ),
                        builder.if_only(
                            L.and_(
                                builder.field(builder.use("__hi"), "v"),
                                builder.not_(builder.field(builder.use("__ho"), "v")),
                            ),
                            L.panic(
                                builder.string("input port "),
                                L.call("net_describe", builder.use("__net")),
                                builder.string(" is not connected to anything"),
                            ),
                        ),
                        # an unused output is fine
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__hi"), "v")),
                            builder.module_builder.return_label("__n"),
                        ),
                        builder.if_only(
                            L.empty(builder.field(builder.use("__net"), "type")),
                            L.panic(
                                builder.string("net ["),
                                L.call("net_describe", builder.use("__net")),
                                builder.string("] has no type"),
                            ),
                        ),
                        builder.let(
                            "__in_range",
                            builder.match_of(
                                builder.field(builder.use("__net"), "store"), "__s", L.true(), entry("var", L.false())
                            ),
                        ),
                        builder.let("__pass", L.false()),
                        pass_body,
                        builder.module_builder.set(builder.use("__pass"), L.true()),
                        pass_body,
                    ),
                ),
            ),
            builder.foreach(
                L.call("all_nodes", builder.use("arg")),
                "__n",
                builder.sequence(
                    L.call("validate_node", builder.use("__n")),
                    builder.if_only(
                        L.and_(
                            builder.field(builder.use("arg"), "procedure"),
                            is_kind(builder, L, builder.use("__n"), "at", "scan_back"),
                        ),
                        L.panic(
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
            L.call("root_port", builder.use("arg")),
            builder.foreach(
                L.call("all_nodes", builder.use("arg")),
                "__n",
                builder.foreach(L.call("nested", builder.use("__n")), "__s", L.call("root_port", builder.use("__s"))),
            ),
        ),
    )
    # validate_node(node): the node kinds' own checks
    variant_ids = lambda v: builder.call_method_no_argument(builder.field(v, "variant"), "id")  # noqa: E731
    BAD = L.panic(
        builder.string("enum "),
        builder.field(builder.use("arg"), "id"),
        builder.string(": the tag of variant "),
        builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
        builder.string(" does not match the tag's type"),
    )
    tag_ok = builder.match_of(
        L.call("resolved_type", L.call("port_named", builder.use("arg"), builder.string("tag"))),
        "__tt",
        None,
        entry(
            "bytes",
            builder.match_of(
                builder.field(builder.use("__v"), "tag"),
                "__tv",
                BAD,
                entry(
                    "bytes",
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                L.length(builder.field(builder.use("__tv"), "v")),
                                builder.field(builder.use("__tt"), "n"),
                            )
                        ),
                        BAD,
                    ),
                ),
            ),
        ),
        entry(
            "bits",
            builder.match_of(builder.field(builder.use("__v"), "tag"), "__tv", BAD, entry("int", builder.sequence())),
        ),
        entry(
            "data",
            builder.match_of(
                builder.call_method_no_argument(builder.field(builder.use("__tt"), "ref"), "view"),
                "__rv",
                BAD,
                entry(
                    "int",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", BAD, entry("int", builder.sequence())
                    ),
                ),
                entry(
                    "bool",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", BAD, entry("bool", builder.sequence())
                    ),
                ),
                entry(
                    "string",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", BAD, entry("str", builder.sequence())
                    ),
                ),
                entry(
                    "bytes",
                    builder.match_of(
                        builder.field(builder.use("__v"), "tag"), "__tv", BAD, entry("bytes", builder.sequence())
                    ),
                ),
            ),
        ),
    )
    payload_ok = builder.sequence(
        builder.let("__pl", builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "payload")),
        builder.match_of(
            builder.use("__pl"),
            "__pr",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.if_only(
                        L.empty(builder.field(builder.use("__v"), "element")),
                        L.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
                            builder.string(" has a payload but no scope"),
                        ),
                    ),
                    builder.let(
                        "__rt",
                        L.call(
                            "resolved_type", L.call("root_port", L.first(builder.field(builder.use("__v"), "element")))
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.call(
                                    builder.lower(builder.field(builder.use("tm"), "ref_text")),
                                    L.call("ptype_ref", builder.use("__rt")),
                                ),
                                builder.call(
                                    builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("__pr")
                                ),
                            )
                        ),
                        L.panic(
                            builder.string("variant "),
                            builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
                            builder.string(" carries "),
                            builder.call(
                                builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("__pr")
                            ),
                            builder.string(" but its scope's root is "),
                            L.call("ptype_text", builder.use("__rt")),
                        ),
                    ),
                ),
            ),
            entry(
                "none",
                builder.if_only(
                    L.nonempty(builder.field(builder.use("__v"), "element")),
                    L.panic(
                        builder.string("variant "),
                        builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "name"),
                        builder.string(" carries nothing but has a scope"),
                    ),
                ),
            ),
        ),
    )
    L.func(
        top,
        "validate_node",
        node_t,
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
                    L.for_range(
                        "__l",
                        "__i",
                        L.length(builder.use("__subs")),
                        builder.let("__a", L.get(builder.use("__subs"), builder.use("__i"))),
                        L.for_range(
                            "__l2",
                            "__j",
                            L.length(builder.use("__subs")),
                            builder.let("__b", L.get(builder.use("__subs"), builder.use("__j"))),
                            builder.if_only(
                                L.and_(
                                    builder.module_builder.operator_gt(builder.use("__j"), builder.use("__i")),
                                    L.and_(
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
                                    L.call(
                                        "readers",
                                        L.call("net_of", builder.field(builder.use("__a"), "port")),
                                        L.false(),
                                    ),
                                    "__ar",
                                    builder.foreach(
                                        L.call(
                                            "readers",
                                            L.call("net_of", builder.field(builder.use("__b"), "port")),
                                            L.false(),
                                        ),
                                        "__br",
                                        builder.if_only(
                                            builder.not_(
                                                L.call(
                                                    "exclusive",
                                                    builder.field(builder.use("__ar"), "node", "scope"),
                                                    builder.field(builder.use("__br"), "node", "scope"),
                                                )
                                            ),
                                            L.panic(
                                                builder.string("range "),
                                                builder.field(builder.use("arg"), "id"),
                                                builder.string(" is used by overlapping ports "),
                                                name(builder.field(builder.use("__a"), "port")),
                                                builder.string(" (-> "),
                                                name(builder.use("__ar")),
                                                builder.string(") and "),
                                                name(builder.field(builder.use("__b"), "port")),
                                                builder.string(" (-> "),
                                                name(builder.use("__br")),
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
                        L.and_(
                            L.empty(builder.field(builder.use("arg"), "variants")),
                            L.empty(builder.field(builder.use("arg"), "default")),
                        ),
                        L.panic(
                            builder.string("enum "),
                            builder.field(builder.use("arg"), "id"),
                            builder.string(" has no variants"),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("arg"), "default"),
                        "__d",
                        builder.sequence(
                            *L.any_(
                                "__used",
                                builder.field(
                                    L.call(
                                        "net_of",
                                        L.call(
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
                                L.panic(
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
                                L.call(
                                    "resolved_type", L.call("root_port", builder.field(builder.use("__d"), "element"))
                                ),
                            ),
                            builder.match_of(
                                builder.call_method_no_argument(
                                    builder.field(builder.use("__d"), "variant"), "payload"
                                ),
                                "__pr",
                                L.panic(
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
                            *L.any_(
                                "__cv",
                                builder.field(builder.use("arg"), "variants"),
                                "__x",
                                builder.equal(
                                    variant_ids(builder.use("__x")),
                                    builder.call_method_no_argument(builder.use("__hv"), "id"),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("arg"), "default"),
                                "__x",
                                builder.if_only(
                                    builder.equal(
                                        variant_ids(builder.use("__x")),
                                        builder.call_method_no_argument(builder.use("__hv"), "id"),
                                    ),
                                    builder.module_builder.set(builder.field(builder.use("__cv"), "v"), L.true()),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__cv"), "v")),
                                L.panic(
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
                        builder.sequence(tag_ok, payload_ok),
                    ),
                ),
            ),
            entry(
                "call",
                builder.foreach(
                    builder.field(builder.field(builder.use("__k"), "procedure"), "params"),
                    "__pp",
                    builder.sequence(
                        *L.any_(
                            "__has",
                            builder.field(builder.use("arg"), "ports"),
                            "__p",
                            builder.equal(
                                builder.field(builder.use("__p"), "name"), builder.field(builder.use("__pp"), "name")
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("__has"), "v")),
                            L.panic(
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
                        *L.any_(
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
                            L.panic(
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
    L.func(
        top,
        "validate_schema",
        L.T("schema"),
        None,
        builder.sequence(
            builder.foreach(builder.field(builder.use("arg"), "tops"), "__s", L.call("validate", builder.use("__s"))),
            builder.foreach(builder.field(builder.use("arg"), "procs"), "__s", L.call("validate", builder.use("__s"))),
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
                                L.panic(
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


def _text(builder, L, top):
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
    L.func(
        top,
        "scope_text",
        builder.tuple(L.T("scope"), L.str_t(), builder.list_type(L.str_t())),
        None,
        builder.sequence(
            builder.push(
                L.argn(2), builder.concatenate(L.argn(1), builder.string("scope "), builder.field(L.argn(0), "id"))
            ),
            builder.foreach(
                builder.field(L.argn(0), "nodes"),
                "__n",
                builder.sequence(
                    builder.push(
                        L.argn(2),
                        builder.concatenate(
                            L.argn(1),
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
                        L.call("nested", builder.use("__n")),
                        "__s",
                        L.call(
                            "scope_text",
                            builder.use("__s"),
                            builder.concatenate(L.argn(1), builder.string("    ")),
                            L.argn(2),
                        ),
                    ),
                ),
            ),
        ),
    )
    L.func(
        top,
        "schema_text",
        L.T("schema"),
        L.str_t(),
        builder.sequence(
            builder.let("__lines", L.new_list(L.str_t())),
            builder.foreach(
                builder.field(builder.use("arg"), "tops"),
                "__s",
                L.call("scope_text", builder.use("__s"), builder.string(""), builder.use("__lines")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "procs"),
                "__s",
                L.call("scope_text", builder.use("__s"), builder.string("procedure "), builder.use("__lines")),
            ),
            builder.return_(builder.join(builder.use("__lines"), "\n")),
        ),
    )


FUNCTIONS += ["plan_deps", "plan_reset_visiting"]


def plan_record(builder, L, top):
    """The traversal state record (declared with the others)."""
    L.record(top, "plan")
    L.impl(
        top,
        "plan",
        entry(
            "seen",
            builder.map_type(
                builder.module_builder.types_constkey(), builder.module_builder.builtin("types", "bool_box")
            ),
        ),
        entry("visiting_cell", builder.list_type(builder.list_type(L.T("node")))),
        entry("out", builder.list_type(L.T("node"))),
        entry("cache", builder.map_type(builder.module_builder.types_constkey(), builder.list_type(L.T("node")))),
    )
