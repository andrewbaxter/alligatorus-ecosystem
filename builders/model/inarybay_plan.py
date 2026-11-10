"""inarybay.atz, part three: the analysis every target generator shares (the crate's codegen.rs without its code
emission): the nodes and nets of a scope, a node's dependencies in a pass, the order its code runs in, which
streams a scope reads, and the schema's validation. See inarybay.py for the module's description."""

from ..eco_mb import p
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


def _key(e, uid):
    return e.mb.as_(uid, e.mb.types_constkey())


def functions(e, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    port_t = L.T("port")
    net_t = L.T("net")
    a0, a1, a2 = L.argn(0), L.argn(1), L.argn(2)
    nodes_t = e.list_type(node_t)

    # all_nodes(scope): the scope's nodes and those of the scopes nested in them (not entering procedures)
    L.func(
        top,
        "all_nodes",
        scope_t,
        nodes_t,
        e.seq(
            e.let("__out", L.new_list(L.rt("node"))),
            e.foreach(
                e.fld(e.v("arg"), "nodes"),
                "__n",
                e.seq(
                    e.push(e.v("__out"), e.v("__n")),
                    e.foreach(
                        L.call("nested", e.v("__n")),
                        "__s",
                        e.foreach(L.call("all_nodes", e.v("__s")), "__m", e.push(e.v("__out"), e.v("__m"))),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # all_nets(scope): the nets touched by the scope's nodes (all of them), ordered by their first port
    L.func(
        top,
        "all_nets",
        scope_t,
        e.list_type(net_t),
        e.seq(
            e.let("__seen", e.map_new(e.mb.types_constkey(), e.mb.builtin("types", "bool_box"))),
            e.let("__out", L.new_list(L.rt("net"))),
            e.foreach(
                L.call("all_nodes", e.v("arg")),
                "__n",
                e.foreach(
                    e.fld(e.v("__n"), "ports"),
                    "__p",
                    e.seq(
                        e.let("__net", L.call("net_of", e.v("__p"))),
                        e.let("__k", _key(e, e.fld(e.v("__net"), "uid"))),
                        e.if_only(
                            e.not_(e.call_m(e.v("__seen"), "has", e.v("__k"))),
                            e.seq(
                                e.call_m(e.v("__seen"), "put", e.tup(e.v("__k"), L.true())),
                                # insert by the first port's creation sequence
                                e.let("__seq", e.fld(L.first(e.fld(e.v("__net"), "ports")), "seq")),
                                e.push(e.v("__out"), e.v("__net")),
                                e.let("__j", e.mb.operator_sub(L.length(e.v("__out")), e.int_of(1))),
                                L.while_(
                                    "__l",
                                    L.and_(
                                        e.mb.operator_gt(e.v("__j"), e.int_of(0)),
                                        e.mb.operator_gt(
                                            e.fld(
                                                L.first(
                                                    e.fld(
                                                        L.get(e.v("__out"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                                                        "ports",
                                                    )
                                                ),
                                                "seq",
                                            ),
                                            e.v("__seq"),
                                        ),
                                    ),
                                    L.set_at(
                                        e.v("__out"),
                                        e.v("__j"),
                                        L.get(e.v("__out"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                                    ),
                                    e.mb.set(e.v("__j"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                                ),
                                L.set_at(e.v("__out"), e.v("__j"), e.v("__net")),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # serial_before(node): the serial node before it in its scope, if any
    L.func(
        top,
        "serial_before",
        node_t,
        nodes_t,
        e.seq(
            e.let("__prev", e.rec(p("v", L.new_list(L.rt("node"))), p("done", L.false()))),
            e.foreach(
                e.fld(e.v("arg"), "scope", "serial_nodes"),
                "__s",
                e.if_only(
                    e.not_(e.fld(e.v("__prev"), "done")),
                    e.if_else(
                        L.same(e.v("__s"), e.v("arg")),
                        e.mb.set(e.fld(e.v("__prev"), "done"), L.true()),
                        e.mb.set(e.fld(e.v("__prev"), "v"), L.new_list(L.rt("node"), e.v("__s"))),
                    ),
                ),
            ),
            e.ret(e.fld(e.v("__prev"), "v")),
        ),
    )
    # resolve_to((port, scope)): the node of `scope` that must run for the port's node to have run: the node itself,
    # the nesting node of the scope it is nested in, or none when it is outside the scope
    L.func(
        top,
        "resolve_to",
        e.tup(port_t, scope_t),
        nodes_t,
        e.mb.labeled(
            "m",
            e.seq(
                e.if_only(
                    L.same(e.fld(a0, "node", "scope"), a1),
                    e.mb.return_to("m", L.new_list(L.rt("node"), e.fld(a0, "node"))),
                ),
                e.let("__at", e.rec(p("s", e.fld(a0, "node", "scope")))),
                L.while_(
                    "__l",
                    L.nonempty(e.fld(e.v("__at"), "s", "parent")),
                    e.let("__p", L.first(e.fld(e.v("__at"), "s", "parent"))),
                    e.if_only(
                        L.same(e.fld(e.v("__p"), "scope"), a1),
                        e.mb.return_to("m", L.new_list(L.rt("node"), e.fld(e.v("__p"), "node"))),
                    ),
                    e.mb.set(e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "scope")),
                ),
                e.mb.return_to("m", L.new_list(L.rt("node"))),
            ),
        ),
    )
    # collect_ports((node, write, role, out)): the node's ports with the role in the pass, and those of the nodes of
    # the scopes nested in it
    L.func(
        top,
        "collect_ports",
        e.tup(node_t, L.bool_t(), L.int_t(), e.list_type(port_t)),
        None,
        e.seq(
            e.foreach(
                e.fld(a0, "ports"),
                "__p",
                e.if_only(e.eq(L.call("role", e.v("__p"), a1), a2), e.push(L.argn(3), e.v("__p"))),
            ),
            e.foreach(
                L.call("nested", a0),
                "__s",
                e.foreach(e.fld(e.v("__s"), "nodes"), "__n", L.call("collect_ports", e.v("__n"), a1, a2, L.argn(3))),
            ),
        ),
    )
    # deps((node, write)): the nodes of the node's scope that run before it in the pass
    push = lambda n: e.seq(  # noqa: E731
        e.let("__c", n),
        e.if_only(
            e.not_(L.same(e.v("__c"), a0)),
            e.seq(
                *L.any_("__dup", e.v("__out"), "__o", L.same(e.v("__o"), e.v("__c"))),
                e.if_only(e.not_(e.fld(e.v("__dup"), "v")), e.push(e.v("__out"), e.v("__c"))),
            ),
        ),
    )
    L.func(
        top,
        "deps",
        e.tup(node_t, L.bool_t()),
        nodes_t,
        e.seq(
            e.let("__scope", e.fld(a0, "scope")),
            e.let("__out", L.new_list(L.rt("node"))),
            e.if_only(
                L.and_(e.not_(a1), e.fld(a0, "serial")),
                e.foreach(L.call("serial_before", a0), "__prev", push(e.v("__prev"))),
            ),
            e.let("__readers", L.new_list(L.rt("port"))),
            L.call("collect_ports", a0, a1, e.int_of(ROLE_READER), e.v("__readers")),
            e.foreach(
                e.v("__readers"),
                "__r",
                e.foreach(
                    L.call("writers", L.call("net_of", e.v("__r")), a1),
                    "__w",
                    e.foreach(L.call("resolve_to", e.v("__w"), e.v("__scope")), "__d", push(e.v("__d"))),
                ),
            ),
            # skipped derived writers check against the winning value, so they run after it
            e.if_only(
                a1,
                e.seq(
                    e.let("__ws", L.new_list(L.rt("port"))),
                    L.call("collect_ports", a0, a1, e.int_of(ROLE_WRITER), e.v("__ws")),
                    e.foreach(
                        e.v("__ws"),
                        "__p",
                        e.if_only(
                            e.fld(e.v("__p"), "derived"),
                            e.foreach(
                                L.call("overriding", L.call("net_of", e.v("__p")), a1, e.v("__p")),
                                "__w",
                                e.foreach(L.call("resolve_to", e.v("__w"), e.v("__scope")), "__d", push(e.v("__d"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # exhaustive(node): exactly one of the node's nested scopes runs on every successful path through it
    L.func(
        top,
        "exhaustive",
        node_t,
        L.bool_t(),
        e.seq(
            e.ret(
                match_kind(
                    e,
                    e.v("arg"),
                    "__k",
                    L.false(),
                    p(
                        "enum_",
                        L.block(
                            "__b",
                            *L.any_(
                                "__unit", e.fld(e.v("arg"), "variants"), "__v", L.empty(e.fld(e.v("__v"), "element"))
                            ),
                            e.not_(e.fld(e.v("__unit"), "v")),
                        ),
                    ),
                    p("sized", L.true()),
                    p("captured", L.true()),
                    p("at", L.true()),
                    p("scan_back", L.true()),
                ),
            )
        ),
    )
    # provided_in((writers, scope)): the value is produced in the scope on every path through it: by a writer in
    # it, or in every nested scope of an exhaustive nesting node
    L.func(
        top,
        "provided_in",
        e.tup(e.list_type(port_t), scope_t),
        L.bool_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.foreach(
                    a0, "__w", e.if_only(L.same(e.fld(e.v("__w"), "node", "scope"), a1), e.mb.return_to("m", L.true()))
                ),
                e.foreach(
                    e.fld(a1, "nodes"),
                    "__n",
                    e.seq(
                        e.let("__nested", L.call("nested", e.v("__n"))),
                        e.if_only(
                            L.and_(L.nonempty(e.v("__nested")), L.call("exhaustive", e.v("__n"))),
                            e.seq(
                                *L.any_(
                                    "__miss", e.v("__nested"), "__s", e.not_(L.call("provided_in", a0, e.v("__s")))
                                ),
                                e.if_only(e.not_(e.fld(e.v("__miss"), "v")), e.mb.return_to("m", L.true())),
                            ),
                        ),
                    ),
                ),
                e.mb.return_to("m", L.false()),
            ),
        ),
    )
    # visit((st, node, write)): the node appended to `st.out` after its dependencies (`st`: {seen, visiting, out,
    # cache}); a cycle panics
    st_t = L.T("plan")
    seen = e.fld(a0, "seen")
    L.func(
        top,
        "visit",
        e.tup(st_t, node_t, L.bool_t()),
        None,
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__k", _key(e, e.fld(a1, "uid"))),
                e.if_only(e.call_m(seen, "has", e.v("__k")), e.mb.return_label("m")),
                *L.any_("__cyc", L.first(e.fld(a0, "visiting_cell")), "__v", L.same(e.v("__v"), a1)),
                e.if_only(
                    e.fld(e.v("__cyc"), "v"),
                    e.seq(
                        e.let("__ids", L.new_list(L.str_t())),
                        e.foreach(
                            L.first(e.fld(a0, "visiting_cell")), "__v", e.push(e.v("__ids"), e.fld(e.v("__v"), "id"))
                        ),
                        e.push(e.v("__ids"), e.fld(a1, "id")),
                        L.panic(
                            e.s("dependency cycle during "),
                            e.if_else(a2, e.dstr("write"), e.dstr("read")),
                            e.s(": "),
                            e.join(e.v("__ids"), " -> "),
                        ),
                    ),
                ),
                e.push(L.first(e.fld(a0, "visiting_cell")), a1),
                e.foreach(L.call("plan_deps", a0, a1, a2), "__d", L.call("visit", a0, e.v("__d"), a2)),
                # pop: rebuild without the last element (a list keeps its elements)
                e.let("__vs", L.first(e.fld(a0, "visiting_cell"))),
                e.let("__keep", L.new_list(L.rt("node"))),
                L.for_range(
                    "__l",
                    "__i",
                    e.mb.operator_sub(L.length(e.v("__vs")), e.int_of(1)),
                    e.push(e.v("__keep"), L.get(e.v("__vs"), e.v("__i"))),
                ),
                L.call("plan_reset_visiting", a0, e.v("__keep")),
                e.call_m(seen, "put", e.tup(e.v("__k"), L.true())),
                e.push(e.fld(a0, "out"), a1),
            ),
        ),
    )
    # order((scope, write)): the scope's nodes in the order their code runs in the pass: every node whose
    # dependencies are done as early as possible, then each serial node in stream order (and after each again
    # what became ready), then the rest in creation order
    eager = L.while_(
        "__eager",
        e.fld(e.v("__prog"), "v"),
        e.mb.set(e.fld(e.v("__prog"), "v"), L.false()),
        e.foreach(
            e.fld(a0, "nodes"),
            "__n",
            e.if_only(
                e.not_(e.call_m(e.fld(e.v("__st"), "seen"), "has", _key(e, e.fld(e.v("__n"), "uid")))),
                e.seq(
                    *L.any_(
                        "__wait",
                        L.call("plan_deps", e.v("__st"), e.v("__n"), a1),
                        "__d",
                        e.not_(e.call_m(e.fld(e.v("__st"), "seen"), "has", _key(e, e.fld(e.v("__d"), "uid")))),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("__wait"), "v")),
                        e.seq(
                            L.call("visit", e.v("__st"), e.v("__n"), a1), e.mb.set(e.fld(e.v("__prog"), "v"), L.true())
                        ),
                    ),
                ),
            ),
        ),
    )

    def run_eager():
        return e.seq(e.mb.set(e.fld(e.v("__prog"), "v"), L.true()), eager)

    L.func(
        top,
        "order",
        e.tup(scope_t, L.bool_t()),
        nodes_t,
        e.seq(
            e.let(
                "__st",
                L.mk(
                    "plan",
                    p("seen", e.map_new(e.mb.types_constkey(), e.mb.builtin("types", "bool_box"))),
                    p("visiting_cell", L.new_list(L.list_t(L.rt("node")), L.new_list(L.rt("node")))),
                    p("out", L.new_list(L.rt("node"))),
                    p("cache", e.map_new(e.mb.types_constkey(), L.list_t(L.rt("node")))),
                ),
            ),
            e.let("__prog", e.rec(p("v", L.true()))),
            run_eager(),
            e.foreach(
                e.fld(a0, "serial_nodes"),
                "__s",
                e.seq(L.call("visit", e.v("__st"), e.v("__s"), a1), run_eager()),
            ),
            e.foreach(e.fld(a0, "nodes"), "__n", L.call("visit", e.v("__st"), e.v("__n"), a1)),
            e.ret(e.fld(e.v("__st"), "out")),
        ),
    )
    # plan_deps((st, node, write)): deps, cached per node
    L.func(
        top,
        "plan_deps",
        e.tup(st_t, node_t, L.bool_t()),
        nodes_t,
        e.seq(
            e.let("__k", _key(e, e.fld(a1, "uid"))),
            e.if_only(
                e.not_(e.call_m(e.fld(a0, "cache"), "has", e.v("__k"))),
                e.call_m(e.fld(a0, "cache"), "put", e.tup(e.v("__k"), L.call("deps", a1, a2))),
            ),
            e.ret(e.call_m(e.fld(a0, "cache"), "get", e.v("__k"))),
        ),
    )
    # plan_reset_visiting((st, nodes)): the visiting stack's elements replaced by `nodes` (a cell: a list of one list)
    L.func(
        top,
        "plan_reset_visiting",
        e.tup(st_t, nodes_t),
        None,
        L.set_at(e.fld(a0, "visiting_cell"), e.int_of(0), a1),
    )

    # --- streams ---
    L.func(
        top,
        "is_isolated",
        scope_t,
        L.bool_t(),
        e.seq(
            e.ret(
                L.and_(L.nonempty(e.fld(e.v("arg"), "parent")), e.fld(L.first(e.fld(e.v("arg"), "parent")), "isolated"))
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
        e.seq(
            e.ret(
                L.or_(
                    L.and_(L.empty(e.fld(e.v("arg"), "parent")), e.not_(e.fld(e.v("arg"), "procedure"))),
                    L.call("is_isolated", e.v("arg")),
                )
            )
        ),
    )
    L.func(
        top,
        "stream_root",
        scope_t,
        scope_t,
        e.seq(
            e.let("__at", e.rec(p("s", e.v("arg")))),
            L.while_(
                "__l",
                L.and_(
                    e.not_(L.call("is_stream_root", e.fld(e.v("__at"), "s"))),
                    L.nonempty(e.fld(e.v("__at"), "s", "parent")),
                ),
                e.mb.set(e.fld(e.v("__at"), "s"), e.fld(L.first(e.fld(e.v("__at"), "s", "parent")), "scope")),
            ),
            e.ret(e.fld(e.v("__at"), "s")),
        ),
    )
    for name, test in [
        ("needs_seek", is_kind(e, L, e.v("__n"), "at", "scan_back")),
        (
            "seeks_from_end",
            match_kind(e, e.v("__n"), "__k", L.false(), p("at", e.fld(e.v("__k"), "end")), p("scan_back", L.true())),
        ),
    ]:
        L.func(
            top,
            name,
            scope_t,
            L.bool_t(),
            e.mb.labeled(
                "m",
                e.seq(
                    e.foreach(
                        e.fld(e.v("arg"), "nodes"),
                        "__n",
                        e.seq(
                            e.if_only(test, e.mb.return_to("m", L.true())),
                            e.foreach(
                                L.call("nested", e.v("__n")),
                                "__s",
                                e.if_only(
                                    L.and_(e.not_(L.call("is_isolated", e.v("__s"))), L.call(name, e.v("__s"))),
                                    e.mb.return_to("m", L.true()),
                                ),
                            ),
                        ),
                    ),
                    e.mb.return_to("m", L.false()),
                ),
            ),
        )

    _validation(e, L, top)
    _text(e, L, top)


def _validation(e, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    name = lambda x: L.call("port_full_name", x)  # noqa: E731
    # validate(scope): a top level scope's or procedure's graph has no problem that would make confusing code
    pass_body = e.seq(
        e.let("__ws", L.call("writers", e.v("__net"), e.v("__pass"))),
        e.foreach(
            L.call("readers", e.v("__net"), e.v("__pass")),
            "__r",
            # a range's buffer is written in place by whichever variant runs; nothing consumes the value
            e.if_only(
                e.not_(L.and_(L.and_(e.v("__pass"), e.v("__in_range")), e.not_(e.fld(e.v("__r"), "input")))),
                e.seq(
                    *L.any_(
                        "__ok",
                        L.call("ancestry", e.fld(e.v("__r"), "node", "scope")),
                        "__a",
                        L.call("provided_in", e.v("__ws"), e.v("__a")),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("__ok"), "v")),
                        e.seq(
                            e.let("__wn", L.new_list(L.str_t())),
                            e.foreach(e.v("__ws"), "__w", e.push(e.v("__wn"), name(e.v("__w")))),
                            L.panic(
                                e.s("port "),
                                name(e.v("__r")),
                                e.s(" reads a value during "),
                                e.if_else(e.v("__pass"), e.dstr("write"), e.dstr("read")),
                                e.s(" but no value is produced on every path that reaches it (producers: "),
                                e.join(e.v("__wn"), ", "),
                                e.s(")"),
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
        e.seq(
            e.foreach(
                L.call("all_nets", e.v("arg")),
                "__net",
                e.mb.labeled(
                    "__n",
                    e.seq(
                        *L.any_("__hi", e.fld(e.v("__net"), "ports"), "__p", e.fld(e.v("__p"), "input")),
                        *L.any_("__ho", e.fld(e.v("__net"), "ports"), "__p", e.not_(e.fld(e.v("__p"), "input"))),
                        e.if_only(
                            L.and_(e.fld(e.v("__hi"), "v"), e.not_(e.fld(e.v("__ho"), "v"))),
                            L.panic(
                                e.s("input port "),
                                L.call("net_describe", e.v("__net")),
                                e.s(" is not connected to anything"),
                            ),
                        ),
                        # an unused output is fine
                        e.if_only(e.not_(e.fld(e.v("__hi"), "v")), e.mb.return_label("__n")),
                        e.if_only(
                            L.empty(e.fld(e.v("__net"), "type")),
                            L.panic(e.s("net ["), L.call("net_describe", e.v("__net")), e.s("] has no type")),
                        ),
                        e.let(
                            "__in_range",
                            e.match_of(e.fld(e.v("__net"), "store"), "__s", L.true(), p("var", L.false())),
                        ),
                        e.let("__pass", L.false()),
                        pass_body,
                        e.mb.set(e.v("__pass"), L.true()),
                        pass_body,
                    ),
                ),
            ),
            e.foreach(
                L.call("all_nodes", e.v("arg")),
                "__n",
                e.seq(
                    L.call("validate_node", e.v("__n")),
                    e.if_only(
                        L.and_(e.fld(e.v("arg"), "procedure"), is_kind(e, L, e.v("__n"), "at", "scan_back")),
                        L.panic(
                            e.s("node "),
                            e.fld(e.v("__n"), "id"),
                            e.s(" seeks, which isn't supported inside procedures (procedure "),
                            e.fld(e.v("arg"), "id"),
                            e.s(")"),
                        ),
                    ),
                ),
            ),
            # every scope has a root
            L.call("root_port", e.v("arg")),
            e.foreach(
                L.call("all_nodes", e.v("arg")),
                "__n",
                e.foreach(L.call("nested", e.v("__n")), "__s", L.call("root_port", e.v("__s"))),
            ),
        ),
    )
    # validate_node(node): the node kinds' own checks
    variant_ids = lambda v: e.call_m0(e.fld(v, "variant"), "id")  # noqa: E731
    BAD = L.panic(
        e.s("enum "),
        e.fld(e.v("arg"), "id"),
        e.s(": the tag of variant "),
        e.call_m0(e.fld(e.v("__v"), "variant"), "name"),
        e.s(" does not match the tag's type"),
    )
    tag_ok = e.match_of(
        L.call("resolved_type", L.call("port_named", e.v("arg"), e.s("tag"))),
        "__tt",
        None,
        p(
            "bytes",
            e.match_of(
                e.fld(e.v("__v"), "tag"),
                "__tv",
                BAD,
                p("bytes", e.if_only(e.not_(e.eq(L.length(e.fld(e.v("__tv"), "v")), e.fld(e.v("__tt"), "n"))), BAD)),
            ),
        ),
        p("bits", e.match_of(e.fld(e.v("__v"), "tag"), "__tv", BAD, p("int", e.seq()))),
        p(
            "data",
            e.match_of(
                e.call_m0(e.fld(e.v("__tt"), "ref"), "view"),
                "__rv",
                BAD,
                p("int", e.match_of(e.fld(e.v("__v"), "tag"), "__tv", BAD, p("int", e.seq()))),
                p("bool", e.match_of(e.fld(e.v("__v"), "tag"), "__tv", BAD, p("bool", e.seq()))),
                p("string", e.match_of(e.fld(e.v("__v"), "tag"), "__tv", BAD, p("str", e.seq()))),
                p("bytes", e.match_of(e.fld(e.v("__v"), "tag"), "__tv", BAD, p("bytes", e.seq()))),
            ),
        ),
    )
    payload_ok = e.seq(
        e.let("__pl", e.call_m0(e.fld(e.v("__v"), "variant"), "payload")),
        e.match_of(
            e.v("__pl"),
            "__pr",
            None,
            p(
                "some",
                e.seq(
                    e.if_only(
                        L.empty(e.fld(e.v("__v"), "element")),
                        L.panic(
                            e.s("variant "),
                            e.call_m0(e.fld(e.v("__v"), "variant"), "name"),
                            e.s(" has a payload but no scope"),
                        ),
                    ),
                    e.let("__rt", L.call("resolved_type", L.call("root_port", L.first(e.fld(e.v("__v"), "element"))))),
                    e.if_only(
                        e.not_(
                            e.eq(
                                e.call(e.lower(e.fld(e.v("tm"), "ref_text")), L.call("ptype_ref", e.v("__rt"))),
                                e.call(e.lower(e.fld(e.v("tm"), "ref_text")), e.v("__pr")),
                            )
                        ),
                        L.panic(
                            e.s("variant "),
                            e.call_m0(e.fld(e.v("__v"), "variant"), "name"),
                            e.s(" carries "),
                            e.call(e.lower(e.fld(e.v("tm"), "ref_text")), e.v("__pr")),
                            e.s(" but its scope's root is "),
                            L.call("ptype_text", e.v("__rt")),
                        ),
                    ),
                ),
            ),
            p(
                "none",
                e.if_only(
                    L.nonempty(e.fld(e.v("__v"), "element")),
                    L.panic(
                        e.s("variant "),
                        e.call_m0(e.fld(e.v("__v"), "variant"), "name"),
                        e.s(" carries nothing but has a scope"),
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
            e,
            e.v("arg"),
            "__k",
            e.seq(),
            p(
                "fixed_range",
                # overlapping sub-ranges only in mutually exclusive enum variants
                e.seq(
                    e.let("__subs", e.fld(e.v("arg"), "subs")),
                    L.for_range(
                        "__l",
                        "__i",
                        L.length(e.v("__subs")),
                        e.let("__a", L.get(e.v("__subs"), e.v("__i"))),
                        L.for_range(
                            "__l2",
                            "__j",
                            L.length(e.v("__subs")),
                            e.let("__b", L.get(e.v("__subs"), e.v("__j"))),
                            e.if_only(
                                L.and_(
                                    e.mb.operator_gt(e.v("__j"), e.v("__i")),
                                    L.and_(
                                        e.mb.operator_lt(
                                            e.fld(e.v("__a"), "start"),
                                            e.mb.operator_add(e.fld(e.v("__b"), "start"), e.fld(e.v("__b"), "len")),
                                        ),
                                        e.mb.operator_lt(
                                            e.fld(e.v("__b"), "start"),
                                            e.mb.operator_add(e.fld(e.v("__a"), "start"), e.fld(e.v("__a"), "len")),
                                        ),
                                    ),
                                ),
                                e.foreach(
                                    L.call("readers", L.call("net_of", e.fld(e.v("__a"), "port")), L.false()),
                                    "__ar",
                                    e.foreach(
                                        L.call("readers", L.call("net_of", e.fld(e.v("__b"), "port")), L.false()),
                                        "__br",
                                        e.if_only(
                                            e.not_(
                                                L.call(
                                                    "exclusive",
                                                    e.fld(e.v("__ar"), "node", "scope"),
                                                    e.fld(e.v("__br"), "node", "scope"),
                                                )
                                            ),
                                            L.panic(
                                                e.s("range "),
                                                e.fld(e.v("arg"), "id"),
                                                e.s(" is used by overlapping ports "),
                                                name(e.fld(e.v("__a"), "port")),
                                                e.s(" (-> "),
                                                name(e.v("__ar")),
                                                e.s(") and "),
                                                name(e.fld(e.v("__b"), "port")),
                                                e.s(" (-> "),
                                                name(e.v("__br")),
                                                e.s(") which aren't in mutually exclusive enum variants"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p(
                "enum_",
                e.seq(
                    e.if_only(
                        L.and_(L.empty(e.fld(e.v("arg"), "variants")), L.empty(e.fld(e.v("arg"), "default"))),
                        L.panic(e.s("enum "), e.fld(e.v("arg"), "id"), e.s(" has no variants")),
                    ),
                    e.foreach(
                        e.fld(e.v("arg"), "default"),
                        "__d",
                        e.seq(
                            *L.any_(
                                "__used",
                                e.fld(
                                    L.call("net_of", L.call("port_named", e.fld(e.v("__d"), "dummy"), e.s("output"))),
                                    "ports",
                                ),
                                "__p",
                                e.fld(e.v("__p"), "input"),
                            ),
                            e.if_only(
                                e.not_(e.fld(e.v("__used"), "v")),
                                L.panic(
                                    e.s("the default variant tag of enum "),
                                    e.fld(e.v("arg"), "id"),
                                    e.s(
                                        " (returned by `default`) must be connected to something (e.g. a field of the"
                                        " variant's object) so the tag can be reproduced when writing"
                                    ),
                                ),
                            ),
                            e.let("__rt", L.call("resolved_type", L.call("root_port", e.fld(e.v("__d"), "element")))),
                            e.match_of(
                                e.call_m0(e.fld(e.v("__d"), "variant"), "payload"),
                                "__pr",
                                L.panic(
                                    e.s("the default variant of enum "),
                                    e.fld(e.v("arg"), "id"),
                                    e.s(" must carry a payload"),
                                ),
                                p("some", e.seq()),
                            ),
                        ),
                    ),
                    # the enum covers every variant of its union (a value of an uncovered one could not be written)
                    e.foreach(
                        e.call_m0(e.fld(e.v("__k"), "type"), "variants"),
                        "__hv",
                        e.seq(
                            *L.any_(
                                "__cv",
                                e.fld(e.v("arg"), "variants"),
                                "__x",
                                e.eq(variant_ids(e.v("__x")), e.call_m0(e.v("__hv"), "id")),
                            ),
                            e.foreach(
                                e.fld(e.v("arg"), "default"),
                                "__x",
                                e.if_only(
                                    e.eq(variant_ids(e.v("__x")), e.call_m0(e.v("__hv"), "id")),
                                    e.mb.set(e.fld(e.v("__cv"), "v"), L.true()),
                                ),
                            ),
                            e.if_only(
                                e.not_(e.fld(e.v("__cv"), "v")),
                                L.panic(
                                    e.s("enum "),
                                    e.fld(e.v("arg"), "id"),
                                    e.s(" is missing variant "),
                                    e.call_m0(e.v("__hv"), "name"),
                                    e.s(" of "),
                                    e.call_m0(e.fld(e.v("__k"), "type"), "name"),
                                ),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.fld(e.v("arg"), "variants"),
                        "__v",
                        e.seq(tag_ok, payload_ok),
                    ),
                ),
            ),
            p(
                "call",
                e.foreach(
                    e.fld(e.fld(e.v("__k"), "procedure"), "params"),
                    "__pp",
                    e.seq(
                        *L.any_(
                            "__has",
                            e.fld(e.v("arg"), "ports"),
                            "__p",
                            e.eq(e.fld(e.v("__p"), "name"), e.fld(e.v("__pp"), "name")),
                        ),
                        e.if_only(
                            e.not_(e.fld(e.v("__has"), "v")),
                            L.panic(
                                e.s("call "),
                                e.fld(e.v("arg"), "id"),
                                e.s(" doesn't connect parameter "),
                                e.fld(e.v("__pp"), "name"),
                                e.s(" of procedure "),
                                e.fld(e.fld(e.v("__k"), "procedure"), "id"),
                            ),
                        ),
                    ),
                ),
            ),
            p(
                "object",
                # every field of the record is connected (its value could not be made otherwise)
                e.foreach(
                    e.call_m0(e.fld(e.v("__k"), "type"), "fields"),
                    "__f",
                    e.seq(
                        *L.any_(
                            "__has",
                            e.fld(e.v("arg"), "fields"),
                            "__x",
                            e.eq(e.call_m0(e.fld(e.v("__x"), "field"), "id"), e.call_m0(e.v("__f"), "id")),
                        ),
                        e.if_only(
                            e.not_(e.fld(e.v("__has"), "v")),
                            L.panic(
                                e.s("object "),
                                e.fld(e.v("arg"), "id"),
                                e.s(" doesn't connect field "),
                                e.call_m0(e.v("__f"), "name"),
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
        e.seq(
            e.foreach(e.fld(e.v("arg"), "tops"), "__s", L.call("validate", e.v("__s"))),
            e.foreach(e.fld(e.v("arg"), "procs"), "__s", L.call("validate", e.v("__s"))),
            e.foreach(
                e.fld(e.v("arg"), "procs"),
                "__pr",
                e.foreach(
                    e.fld(e.v("arg"), "tops"),
                    "__s",
                    e.match_of(
                        e.fld(e.v("__s"), "config"),
                        "__c",
                        None,
                        p(
                            "some",
                            e.if_only(
                                e.eq(e.fld(e.v("__c"), "prefix"), e.fld(e.v("__pr"), "id")),
                                L.panic(
                                    e.s("procedure id "),
                                    e.fld(e.v("__pr"), "id"),
                                    e.s(" collides with a top level scope prefix"),
                                ),
                            ),
                        ),
                        p("none", e.seq()),
                    ),
                ),
            ),
        ),
    )


def _text(e, L, top):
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
        e.tup(L.T("scope"), L.str_t(), e.list_type(L.str_t())),
        None,
        e.seq(
            e.push(L.argn(2), e.cat(L.argn(1), e.s("scope "), e.fld(L.argn(0), "id"))),
            e.foreach(
                e.fld(L.argn(0), "nodes"),
                "__n",
                e.seq(
                    e.push(
                        L.argn(2),
                        e.cat(
                            L.argn(1),
                            e.s("  "),
                            e.fld(e.v("__n"), "id"),
                            e.s(": "),
                            match_kind(e, e.v("__n"), "__k", None, *[p(tag, e.dstr(tag)) for tag in tags]),
                        ),
                    ),
                    e.foreach(
                        L.call("nested", e.v("__n")),
                        "__s",
                        L.call("scope_text", e.v("__s"), e.cat(L.argn(1), e.s("    ")), L.argn(2)),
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
        e.seq(
            e.let("__lines", L.new_list(L.str_t())),
            e.foreach(e.fld(e.v("arg"), "tops"), "__s", L.call("scope_text", e.v("__s"), e.s(""), e.v("__lines"))),
            e.foreach(
                e.fld(e.v("arg"), "procs"),
                "__s",
                L.call("scope_text", e.v("__s"), e.s("procedure "), e.v("__lines")),
            ),
            e.ret(e.join(e.v("__lines"), "\n")),
        ),
    )


FUNCTIONS += ["plan_deps", "plan_reset_visiting"]


def plan_record(e, L, top):
    """The traversal state record (declared with the others)."""
    L.record(top, "plan")
    L.impl(
        top,
        "plan",
        p("seen", e.map_type(e.mb.types_constkey(), e.mb.builtin("types", "bool_box"))),
        p("visiting_cell", e.list_type(e.list_type(L.T("node")))),
        p("out", e.list_type(L.T("node"))),
        p("cache", e.map_type(e.mb.types_constkey(), e.list_type(L.T("node")))),
    )
