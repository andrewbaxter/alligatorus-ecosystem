"""inarybay.atz, part one: the graph's records and unions, and the graph primitives (ids, scopes, nodes, ports,
nets, `connect`). See inarybay.py for the module's description."""

from ..eco_mb import p

# Node kinds: tag -> payload fields (name, spec). Specs: int, long, bool, str, ubytes, handle (a themodel type
# handle), scope, value (a target function value), constv.
KINDS = {
    "fixed_range": [("len", "int")],
    "int": [("big", "bool"), ("signed", "bool")],
    "align": [("shift", "int"), ("alignment", "int")],
    "dynamic_bytes": [],
    "delimited_bytes": [("delimiter", "ubytes")],
    "remaining_bytes": [],
    "varint": [("zigzag", "bool")],
    # mode: 0 dynamic (count from `len`), 1 fixed (`count`), 2 to the end, 3 until `stop`
    "array": [("mode", "int"), ("count", "int")],
    "captured": [],
    "at": [("end", "bool")],
    "scan_back": [("signature", "ubytes"), ("max_distance", "long")],
    "enum_": [("type", "handle")],
    "enum_tag": [],
    "option": [],
    "sized": [],
    "call": [("procedure", "scope")],
    "serial_custom": [("read", "value"), ("write", "value")],
    "custom": [("read", "value"), ("write", "value")],
    "derive": [("code", "value")],
    "check": [("code", "value")],
    "assert_eq": [],
    "computed": [("check", "value"), ("compute", "value")],
    "const_": [("value", "constv")],
    "object": [("type", "handle")],
    "root": [],
    "param": [("name", "str")],
    "stop": [],
    "bool_": [],
    "float_": [("big", "bool")],
    "string_utf8": [],
}

# Kinds with a nested scope of their own (the `element`), vs enum (variant scopes) and call (a procedure).
ELEMENT_KINDS = ["array", "captured", "at", "scan_back", "option", "sized"]

PTYPES = {"bytes": [("n", "int")], "bits": [("n", "int")], "data": [("ref", "ref")]}
CONS = {"any": [], "any_int": [], "bytes_or_bits": [], "exact": [("t", "ptype")]}
STORES = {
    "var": [],
    "slice": [("seg", "node"), ("seg_len", "int"), ("start", "int"), ("len", "int")],
    "bits": [("seg", "node"), ("start_bit", "int"), ("bits", "int"), ("msb", "bool")],
}
CONSTVS = {"int": [("v", "long")], "bool": [("v", "bool")], "str": [("v", "str")], "bytes": [("v", "ubytes")]}

# port roles
ROLE_NONE = 0
ROLE_WRITER = 1
ROLE_READER = 2


def _spec_type(e, L, spec):
    if spec == "int":
        return L.int_t()
    if spec == "long":
        return L.long_t()
    if spec == "bool":
        return L.bool_t()
    if spec == "str":
        return L.str_t()
    if spec == "ubytes":
        return L.ubytes_t()
    if spec == "handle":
        return e.fld(e.v("tm"), "handle", "type")
    if spec == "ref":
        return e.fld(e.v("tm"), "ref", "type")
    if spec == "value":
        return e.mb.eval_value()
    if spec == "scope":
        return L.T("scope")
    if spec == "node":
        return L.T("node")
    if spec == "ptype":
        return L.UT("ptype")
    if spec == "constv":
        return L.UT("constv")
    raise ValueError(spec)


UNIONS = [("kind", "k", KINDS), ("ptype", "pt", PTYPES), ("cons", "cn", CONS), ("store", "st", STORES)]
UNIONS.append(("constv", "cv", CONSTVS))

RECORDS = [
    "schema",
    "config",
    "scope",
    "parent",
    "param",
    "node",
    "port",
    "net",
    "variant",
    "default",
    "sub",
    "objfield",
    "range",
]


def records(e, L, top):
    """Declares every record and union (so any may name any), then gives them their fields and variants."""
    for name in RECORDS:
        L.record(top, name)
    for uname, prefix, variants in UNIONS:
        L.union(top, uname)
        for tag in variants:
            L.record(top, prefix + "_" + tag)
    lst = lambda n: e.list_type(L.T(n))  # noqa: E731
    opt = lambda t_: e.call(e.mb.types_option(), t_)  # noqa: E731
    tm = lambda *xs: e.fld(e.v("tm"), *xs)  # noqa: E731
    L.impl(
        top,
        "schema",
        p("uid", L.unique_t()),
        p("seq", e.list_type(L.int_t())),
        p("tops", lst("scope")),
        p("procs", lst("scope")),
    )
    L.impl(top, "config", p("prefix", L.str_t()), p("read", L.bool_t()), p("write", L.bool_t()))
    L.impl(
        top,
        "scope",
        p("id", L.str_t()),
        p("uid", L.unique_t()),
        p("schema", L.T("schema")),
        p("seq", e.list_type(L.int_t())),
        p("config", opt(L.T("config"))),
        p("parent", lst("parent")),
        p("nodes", lst("node")),
        p("serial_nodes", lst("node")),
        p("root", lst("port")),
        p("ids", e.list_type(L.str_t())),
        p("procedure", L.bool_t()),
        p("params", lst("param")),
    )
    L.impl(
        top,
        "parent",
        p("scope", L.T("scope")),
        p("node", L.T("node")),
        p("escapable", L.bool_t()),
        p("isolated", L.bool_t()),
    )
    L.impl(top, "param", p("name", L.str_t()), p("port", L.T("port")))
    L.impl(
        top,
        "node",
        p("id", L.str_t()),
        p("uid", L.unique_t()),
        p("seq", L.int_t()),
        p("scope", L.T("scope")),
        p("serial", L.bool_t()),
        p("ports", lst("port")),
        p("kind", L.UT("kind")),
        p("element", lst("scope")),
        p("variants", lst("variant")),
        p("default", lst("default")),
        p("subs", lst("sub")),
        p("fields", lst("objfield")),
    )
    L.impl(
        top,
        "port",
        p("uid", L.unique_t()),
        p("seq", L.int_t()),
        p("node", L.T("node")),
        p("name", L.str_t()),
        p("input", L.bool_t()),
        p("cons", L.UT("cons")),
        p("role", L.int_t()),
        p("derived", L.bool_t()),
        p("net", lst("net")),
    )
    L.impl(
        top,
        "net",
        p("uid", L.unique_t()),
        p("ports", lst("port")),
        p("type", e.list_type(L.UT("ptype"))),
        p("store", L.UT("store")),
    )
    L.impl(top, "variant", p("variant", tm("variant", "type")), p("tag", L.UT("constv")), p("element", lst("scope")))
    L.impl(top, "default", p("variant", tm("variant", "type")), p("dummy", L.T("node")), p("element", L.T("scope")))
    L.impl(top, "sub", p("start", L.int_t()), p("len", L.int_t()), p("port", L.T("port")))
    L.impl(top, "objfield", p("field", tm("field", "type")), p("port", L.T("port")))
    L.impl(top, "range", p("node", L.T("node")), p("cursor", e.list_type(L.int_t())), p("msb", L.bool_t()))
    for uname, prefix, variants in UNIONS:
        for tag, fields in variants.items():
            L.impl(top, prefix + "_" + tag, *[p(name, _spec_type(e, L, spec)) for name, spec in fields])
            L.variant(top, uname, tag, prefix + "_" + tag)


def kind(e, L, tag, *fields):
    """A node kind value, in a body."""
    return L.uv("kind", tag, L.mk("k_" + tag, *fields))


def ptype(e, L, tag, *fields):
    return L.uv("ptype", tag, L.mk("pt_" + tag, *fields))


def cons(e, L, tag, *fields):
    return L.uv("cons", tag, L.mk("cn_" + tag, *fields))


def store(e, L, tag, *fields):
    return L.uv("store", tag, L.mk("st_" + tag, *fields))


def match_kind(e, node, bind, fallback, *cases):
    return e.match_of(e.fld(node, "kind"), bind, fallback, *cases)


def is_kind(e, L, node, *tags):
    """Whether the node's kind is one of `tags`."""
    return e.match_of(e.fld(node, "kind"), "__ik", L.false(), *[p(tag, L.true()) for tag in tags])


def ref_of(e, L, name, *args):
    """A themodel ref constructor call, in a body."""
    r = e.lower(e.fld(e.v("tm"), "ref"))
    if not args:
        return e.call(e.fld(r, name), e.tup())
    return e.call(e.fld(r, name), args[0])


# Functions of this part, declared ahead.
FUNCTIONS = [
    "str_bytes",
    "seq_has",
    "seq_ends",
    "seq_starts",
    "next_seq",
    "take_id",
    "ancestry",
    "is_anc",
    "common",
    "crosses",
    "can_share",
    "exclusive",
    "new_scope",
    "sub_scope",
    "new_node",
    "new_port",
    "port_named",
    "net_of",
    "port_type",
    "resolved_type",
    "root_port",
    "root_type",
    "ptype_text",
    "ptype_ref",
    "ptype_width",
    "accepts",
    "role",
    "writers",
    "overriding",
    "readers",
    "owner",
    "assign_mode",
    "connect",
    "inputs_of",
    "contexts_of",
    "nested",
    "port_full_name",
    "net_describe",
]


def functions(e, L, top):
    _strings(e, L, top)
    _scopes(e, L, top)
    _ports(e, L, top)
    _nets(e, L, top)
    _derivable(e, L, top)
    _connect(e, L, top)


def _strings(e, L, top):
    a0, a1 = L.argn(0), L.argn(1)
    L.func(
        top,
        "str_bytes",
        L.str_t(),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.new_list(L.ubyte_t())),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "__sb",
                e.push(e.v("__out"), e.call_m(e.v("__sb"), "wrap", L.ubyte_t())),
            ),
            e.ret(e.v("__out")),
        ),
    )

    def match_at(hay, needle, at, label):
        """Statements setting `__m` to whether `needle` occurs in `hay` at `at` (spliced: a binding is local to its
        sequence)."""
        return [
            e.let("__m", e.rec(p("v", L.true()))),
            L.for_range(
                label,
                "__j",
                L.length(needle),
                e.if_only(
                    e.not_(e.eq(L.get(hay, e.mb.operator_add(at, e.v("__j"))), L.get(needle, e.v("__j")))),
                    e.mb.set(e.fld(e.v("__m"), "v"), L.false()),
                ),
            ),
        ]

    pair = e.tup(L.ubytes_t(), L.ubytes_t())
    L.func(
        top,
        "seq_has",
        pair,
        L.bool_t(),
        e.seq(
            e.let("__found", e.rec(p("v", L.false()))),
            e.let("__last", e.mb.operator_sub(L.length(a0), L.length(a1))),
            L.for_range(
                "__l",
                "__i",
                e.mb.operator_add(e.v("__last"), e.int_of(1)),
                *match_at(a0, a1, e.v("__i"), "__l2"),
                e.if_only(e.fld(e.v("__m"), "v"), e.mb.set(e.fld(e.v("__found"), "v"), L.true())),
            ),
            e.ret(e.fld(e.v("__found"), "v")),
        ),
    )
    L.func(
        top,
        "seq_ends",
        pair,
        L.bool_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__at", e.mb.operator_sub(L.length(a0), L.length(a1))),
                e.if_only(e.mb.operator_lt(e.v("__at"), e.int_of(0)), e.mb.return_to("m", L.false())),
                *match_at(a0, a1, e.v("__at"), "__l"),
                e.mb.return_to("m", e.fld(e.v("__m"), "v")),
            ),
        ),
    )
    L.func(
        top,
        "seq_starts",
        pair,
        L.bool_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.if_only(e.mb.operator_lt(L.length(a0), L.length(a1)), e.mb.return_to("m", L.false())),
                *match_at(a0, a1, e.int_of(0), "__l"),
                e.mb.return_to("m", e.fld(e.v("__m"), "v")),
            ),
        ),
    )


def _scopes(e, L, top):
    scope_t = L.T("scope")
    a0, a1 = L.argn(0), L.argn(1)
    L.func(
        top,
        "next_seq",
        scope_t,
        L.int_t(),
        e.seq(
            e.let("__cell", L.arg("seq")),
            e.let("__v", L.first(e.v("__cell"))),
            L.set_at(e.v("__cell"), e.int_of(0), e.mb.operator_add(e.v("__v"), e.int_of(1))),
            e.ret(e.v("__v")),
        ),
    )
    # take_id((scope, id)): ids are unique within the chain of scopes that can share values; a user id holds no
    # double underscore (reserved for generated ids) unless it is one of the internal suffixes
    internal = ["__serial", "__scope", "__rust_root", "__tag", "__stop"]
    idb = L.call("str_bytes", a1)
    L.func(
        top,
        "take_id",
        e.tup(scope_t, L.str_t()),
        None,
        e.seq(
            e.let("__b", idb),
            e.if_only(
                L.call("seq_has", e.v("__b"), L.call("str_bytes", e.s("__"))),
                e.seq(
                    e.let("__ok", e.rec(p("v", L.call("seq_starts", e.v("__b"), L.call("str_bytes", e.s("param__")))))),
                    *[
                        e.if_only(
                            L.call("seq_ends", e.v("__b"), L.call("str_bytes", e.s(suffix))),
                            e.mb.set(e.fld(e.v("__ok"), "v"), L.true()),
                        )
                        for suffix in internal
                    ],
                    e.if_only(
                        e.not_(e.fld(e.v("__ok"), "v")),
                        L.panic(
                            e.s("id "), a1, e.s(" contains a double underscore, which is reserved for generated ids")
                        ),
                    ),
                ),
            ),
            e.let("__at", e.rec(p("s", a0), p("go", L.true()))),
            L.while_(
                "__l",
                e.fld(e.v("__at"), "go"),
                e.foreach(
                    e.fld(e.v("__at"), "s", "ids"),
                    "__x",
                    e.if_only(
                        e.eq(e.v("__x"), a1),
                        L.panic(e.s("id "), a1, e.s(" already used in scope "), e.fld(e.v("__at"), "s", "id")),
                    ),
                ),
                e.mb.set(e.fld(e.v("__at"), "go"), L.false()),
                e.foreach(
                    e.fld(e.v("__at"), "s", "parent"),
                    "__p",
                    e.if_only(
                        e.fld(e.v("__p"), "escapable"),
                        e.seq(
                            e.mb.set(e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "scope")),
                            e.mb.set(e.fld(e.v("__at"), "go"), L.true()),
                        ),
                    ),
                ),
            ),
            e.push(e.fld(a0, "ids"), a1),
        ),
    )
    # ancestry(scope): the scope, then its parents up to the top
    L.func(
        top,
        "ancestry",
        scope_t,
        e.list_type(scope_t),
        e.seq(
            e.let("__out", L.new_list(L.rt("scope"), e.v("arg"))),
            e.let("__at", e.rec(p("s", e.v("arg")), p("go", L.true()))),
            L.while_(
                "__l",
                e.fld(e.v("__at"), "go"),
                e.mb.set(e.fld(e.v("__at"), "go"), L.false()),
                e.foreach(
                    e.fld(e.v("__at"), "s", "parent"),
                    "__p",
                    e.seq(
                        e.push(e.v("__out"), e.fld(e.v("__p"), "scope")),
                        e.mb.set(e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "scope")),
                        e.mb.set(e.fld(e.v("__at"), "go"), L.true()),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # is_anc((a, b)): a is b or one of b's ancestors
    L.func(
        top,
        "is_anc",
        e.tup(scope_t, scope_t),
        L.bool_t(),
        e.seq(
            *L.any_("__r", L.call("ancestry", a1), "__s", L.same(e.v("__s"), a0)),
            e.ret(e.fld(e.v("__r"), "v")),
        ),
    )
    # common((a, b)): the nearest scope that is an ancestor (or self) of both
    L.func(
        top,
        "common",
        e.tup(scope_t, scope_t),
        scope_t,
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__ob", L.call("ancestry", a1)),
                e.foreach(
                    L.call("ancestry", a0),
                    "__s",
                    e.foreach(
                        e.v("__ob"), "__o", e.if_only(L.same(e.v("__o"), e.v("__s")), e.mb.return_to("m", e.v("__s")))
                    ),
                ),
                L.panic(
                    e.s("scopes "),
                    e.fld(a0, "id"),
                    e.s(" and "),
                    e.fld(a1, "id"),
                    e.s(" are in different top level scopes or procedures; values enter procedures through parameters"),
                ),
            ),
        ),
    )
    # crosses((s, upto)): a boundary that values cannot cross (an array element's) lies between s and its ancestor
    L.func(
        top,
        "crosses",
        e.tup(scope_t, scope_t),
        L.bool_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__at", e.rec(p("s", a0))),
                L.while_(
                    "__l",
                    e.not_(L.same(e.fld(e.v("__at"), "s"), a1)),
                    e.let("__p", L.first(e.fld(e.v("__at"), "s", "parent"))),
                    e.if_only(e.not_(e.fld(e.v("__p"), "escapable")), e.mb.return_to("m", L.true())),
                    e.mb.set(e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "scope")),
                ),
                e.mb.return_to("m", L.false()),
            ),
        ),
    )
    L.func(
        top,
        "can_share",
        e.tup(scope_t, scope_t),
        L.bool_t(),
        e.seq(
            e.let("__c", L.call("common", a0, a1)),
            e.ret(
                L.and_(
                    e.not_(L.call("crosses", a0, e.v("__c"))),
                    e.not_(L.call("crosses", a1, e.v("__c"))),
                )
            ),
        ),
    )
    # exclusive((a, b)): the scopes are in different variants of one enum (so at most one of them runs)
    child_of = [
        e.let("__o", L.new_list(L.rt("parent"))),
        e.let("__at", e.rec(p("s", e.v("__start")), p("go", L.true()))),
        L.while_(
            "__l",
            L.and_(e.fld(e.v("__at"), "go"), e.not_(L.same(e.fld(e.v("__at"), "s"), e.v("__c")))),
            e.let("__p", L.first(e.fld(e.v("__at"), "s", "parent"))),
            e.if_else(
                L.same(e.fld(e.v("__p"), "scope"), e.v("__c")),
                e.seq(e.push(e.v("__o"), e.v("__p")), e.mb.set(e.fld(e.v("__at"), "go"), L.false())),
                e.mb.set(e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "scope")),
            ),
        ),
    ]
    L.func(
        top,
        "exclusive",
        e.tup(scope_t, scope_t),
        L.bool_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__c", L.call("common", a0, a1)),
                e.let("__start", a0),
                *child_of,
                e.let("__pa", e.v("__o")),
                e.mb.set(e.v("__start"), a1),
                *child_of,
                e.let("__pb", e.v("__o")),
                e.if_only(L.empty(e.v("__pa")), e.mb.return_to("m", L.false())),
                e.if_only(L.empty(e.v("__pb")), e.mb.return_to("m", L.false())),
                e.let("__x", L.first(e.v("__pa"))),
                e.let("__y", L.first(e.v("__pb"))),
                e.mb.return_to(
                    "m",
                    L.and_(
                        L.same(e.fld(e.v("__x"), "node"), e.fld(e.v("__y"), "node")), e.fld(e.v("__x"), "escapable")
                    ),
                ),
            ),
        ),
    )
    # new_scope((schema, id, config, seq)): a scope taking its id and its serial id
    L.func(
        top,
        "new_scope",
        e.tup(L.T("schema"), L.str_t(), e.call(e.mb.types_option(), L.T("config")), e.list_type(L.int_t())),
        scope_t,
        e.seq(
            e.let(
                "__s",
                L.mk(
                    "scope",
                    p("id", L.argn(1)),
                    p("uid", L.uniq()),
                    p("schema", L.argn(0)),
                    p("seq", L.argn(3)),
                    p("config", L.argn(2)),
                    p("parent", L.new_list(L.rt("parent"))),
                    p("nodes", L.new_list(L.rt("node"))),
                    p("serial_nodes", L.new_list(L.rt("node"))),
                    p("root", L.new_list(L.rt("port"))),
                    p("ids", L.new_list(L.str_t())),
                    p("procedure", L.false()),
                    p("params", L.new_list(L.rt("param"))),
                ),
            ),
            L.call("take_id", e.v("__s"), L.argn(1)),
            L.call("take_id", e.v("__s"), e.cat(L.argn(1), e.s("__serial"))),
            e.ret(e.v("__s")),
        ),
    )
    # sub_scope({scope, id, node, escapable, isolated, take}): a scope nested in `scope` by the nesting node;
    # `take`: the parent takes the nested scope's id too
    L.func(
        top,
        "sub_scope",
        e.rec(
            p("scope", scope_t),
            p("id", L.str_t()),
            p("node", L.T("node")),
            p("escapable", L.bool_t()),
            p("isolated", L.bool_t()),
            p("take", L.bool_t()),
        ),
        scope_t,
        e.seq(
            e.let(
                "__s",
                L.call(
                    "new_scope", L.arg("scope", "schema"), L.arg("id"), L.none(L.rt("config")), L.arg("scope", "seq")
                ),
            ),
            e.push(
                e.fld(e.v("__s"), "parent"),
                L.mk(
                    "parent",
                    p("scope", L.arg("scope")),
                    p("node", L.arg("node")),
                    p("escapable", L.arg("escapable")),
                    p("isolated", L.arg("isolated")),
                ),
            ),
            e.if_only(L.arg("take"), L.call("take_id", L.arg("scope"), L.arg("id"))),
            e.ret(e.v("__s")),
        ),
    )
    # new_node({scope, id, serial, kind, internal}): a node registered in the scope (user ids hold no `__`;
    # generated ones must)
    L.func(
        top,
        "new_node",
        e.rec(
            p("scope", scope_t),
            p("id", L.str_t()),
            p("serial", L.bool_t()),
            p("kind", L.UT("kind")),
            p("internal", L.bool_t()),
        ),
        L.T("node"),
        e.seq(
            e.let("__dbl", L.call("seq_has", L.call("str_bytes", L.arg("id")), L.call("str_bytes", e.s("__")))),
            e.if_else(
                L.arg("internal"),
                e.if_only(e.not_(e.v("__dbl")), L.panic(e.s("internal node id "), L.arg("id"), e.s(" must hold __"))),
                e.if_only(
                    e.v("__dbl"),
                    L.panic(L.arg("id"), e.s(" contains a double underscore, which is reserved for generated ids")),
                ),
            ),
            L.call("take_id", L.arg("scope"), L.arg("id")),
            e.let(
                "__n",
                L.mk(
                    "node",
                    p("id", L.arg("id")),
                    p("uid", L.uniq()),
                    p("seq", L.call("next_seq", L.arg("scope"))),
                    p("scope", L.arg("scope")),
                    p("serial", L.arg("serial")),
                    p("ports", L.new_list(L.rt("port"))),
                    p("kind", L.arg("kind")),
                    p("element", L.new_list(L.rt("scope"))),
                    p("variants", L.new_list(L.rt("variant"))),
                    p("default", L.new_list(L.rt("default"))),
                    p("subs", L.new_list(L.rt("sub"))),
                    p("fields", L.new_list(L.rt("objfield"))),
                ),
            ),
            e.if_only(L.arg("serial"), e.push(L.arg("scope", "serial_nodes"), e.v("__n"))),
            e.push(L.arg("scope", "nodes"), e.v("__n")),
            e.ret(e.v("__n")),
        ),
    )
    # nested(node): the scopes nested in the node: an enum's variant scopes (the default's last), an element
    L.func(
        top,
        "nested",
        L.T("node"),
        e.list_type(scope_t),
        e.seq(
            e.let("__out", L.new_list(L.rt("scope"))),
            e.foreach(e.fld(e.v("arg"), "element"), "__s", e.push(e.v("__out"), e.v("__s"))),
            e.foreach(
                e.fld(e.v("arg"), "variants"),
                "__v",
                e.foreach(e.fld(e.v("__v"), "element"), "__s", e.push(e.v("__out"), e.v("__s"))),
            ),
            e.foreach(e.fld(e.v("arg"), "default"), "__d", e.push(e.v("__out"), e.fld(e.v("__d"), "element"))),
            e.ret(e.v("__out")),
        ),
    )


def _ports(e, L, top):
    node_t = L.T("node")
    port_t = L.T("port")
    opt_pt = e.list_type(L.UT("ptype"))
    # new_port({node, name, input, cons, type, store, role, derived}): a port in a net of its own (`type`: zero or
    # one ptype; `store`: where the net's value lives)
    L.func(
        top,
        "new_port",
        e.rec(
            p("node", node_t),
            p("name", L.str_t()),
            p("input", L.bool_t()),
            p("cons", L.UT("cons")),
            p("type", opt_pt),
            p("store", L.UT("store")),
            p("role", L.int_t()),
            p("derived", L.bool_t()),
        ),
        port_t,
        e.seq(
            e.let("__nets", L.new_list(L.rt("net"))),
            e.let(
                "__p",
                L.mk(
                    "port",
                    p("uid", L.uniq()),
                    p("seq", L.call("next_seq", L.arg("node", "scope"))),
                    p("node", L.arg("node")),
                    p("name", L.arg("name")),
                    p("input", L.arg("input")),
                    p("cons", L.arg("cons")),
                    p("role", L.arg("role")),
                    p("derived", L.arg("derived")),
                    p("net", e.v("__nets")),
                ),
            ),
            e.push(
                e.v("__nets"),
                L.mk(
                    "net",
                    p("uid", L.uniq()),
                    p("ports", L.new_list(L.rt("port"), e.v("__p"))),
                    p("type", L.arg("type")),
                    p("store", L.arg("store")),
                ),
            ),
            e.push(L.arg("node", "ports"), e.v("__p")),
            e.ret(e.v("__p")),
        ),
    )
    # port_named((node, name)): the node's port of that name
    L.func(
        top,
        "port_named",
        e.tup(node_t, L.str_t()),
        port_t,
        e.mb.labeled(
            "m",
            e.seq(
                e.foreach(
                    e.fld(L.argn(0), "ports"),
                    "__p",
                    e.if_only(e.eq(e.fld(e.v("__p"), "name"), L.argn(1)), e.mb.return_to("m", e.v("__p"))),
                ),
                L.panic(e.s("node "), e.fld(L.argn(0), "id"), e.s(" has no port "), L.argn(1)),
            ),
        ),
    )
    L.func(top, "net_of", port_t, L.T("net"), e.seq(e.ret(L.first(e.fld(e.v("arg"), "net")))))
    L.func(
        top,
        "port_full_name",
        port_t,
        L.str_t(),
        e.seq(e.ret(e.cat(e.fld(e.v("arg"), "node", "id"), e.s("."), e.fld(e.v("arg"), "name")))),
    )
    # root_port(scope): the input of the scope's root node (panics without one)
    L.func(
        top,
        "root_port",
        L.T("scope"),
        port_t,
        e.seq(
            e.if_only(
                L.empty(e.fld(e.v("arg"), "root")),
                L.panic(e.s("scope "), e.fld(e.v("arg"), "id"), e.s(" has no rust root")),
            ),
            e.ret(L.first(e.fld(e.v("arg"), "root"))),
        ),
    )
    # root_type(scope): the type of the scope's root, if it has one and it is known
    L.func(
        top,
        "root_type",
        L.T("scope"),
        opt_pt,
        e.seq(
            e.ret(
                e.if_else(
                    L.empty(e.fld(e.v("arg"), "root")),
                    L.new_list(L.ut("ptype")),
                    L.call("port_type", L.first(e.fld(e.v("arg"), "root"))),
                )
            )
        ),
    )
    # ptype_ref(ptype): the data type of a value of the ptype (fixed bytes are bytes, a bit field the unsigned
    # int it is carried as)
    L.func(
        top,
        "ptype_width",
        L.int_t(),
        L.int_t(),
        e.seq(
            e.ret(
                e.if_else(
                    e.mb.operator_le(e.v("arg"), e.int_of(8)),
                    e.int_of(8),
                    e.if_else(
                        e.mb.operator_le(e.v("arg"), e.int_of(16)),
                        e.int_of(16),
                        e.if_else(e.mb.operator_le(e.v("arg"), e.int_of(32)), e.int_of(32), e.int_of(64)),
                    ),
                )
            )
        ),
    )
    L.func(
        top,
        "ptype_ref",
        L.UT("ptype"),
        e.fld(e.v("tm"), "ref", "type"),
        e.seq(
            e.ret(
                e.match_of(
                    e.v("arg"),
                    "__t",
                    None,
                    p("bytes", ref_of(e, L, "bytes")),
                    p(
                        "bits",
                        ref_of(
                            e,
                            L,
                            "int",
                            e.rec(p("signed", L.false()), p("bits", L.call("ptype_width", e.fld(e.v("__t"), "n")))),
                        ),
                    ),
                    p("data", e.fld(e.v("__t"), "ref")),
                )
            )
        ),
    )
    L.func(
        top,
        "ptype_text",
        L.UT("ptype"),
        L.str_t(),
        e.seq(
            e.ret(
                e.match_of(
                    e.v("arg"),
                    "__t",
                    None,
                    p("bytes", e.cat(e.s("bytes("), e.to_str(e.fld(e.v("__t"), "n")), e.s(")"))),
                    p("bits", e.cat(e.to_str(e.fld(e.v("__t"), "n")), e.s(" bits"))),
                    p("data", e.call(e.lower(e.fld(e.v("tm"), "ref_text")), e.fld(e.v("__t"), "ref"))),
                )
            )
        ),
    )
    # accepts((cons, ptype))
    L.func(
        top,
        "accepts",
        e.tup(L.UT("cons"), L.UT("ptype")),
        L.bool_t(),
        e.seq(
            e.ret(
                e.match_of(
                    L.argn(0),
                    "__c",
                    None,
                    p("any", L.true()),
                    p(
                        "any_int",
                        e.match_of(
                            L.argn(1),
                            "__t",
                            L.false(),
                            p(
                                "data",
                                e.match_of(
                                    e.call_m0(e.fld(e.v("__t"), "ref"), "view"), "__rv", L.false(), p("int", L.true())
                                ),
                            ),
                        ),
                    ),
                    p(
                        "bytes_or_bits",
                        e.match_of(L.argn(1), "__t", L.false(), p("bytes", L.true()), p("bits", L.true())),
                    ),
                    p(
                        "exact",
                        e.eq(L.call("ptype_text", e.fld(e.v("__c"), "t")), L.call("ptype_text", L.argn(1))),
                    ),
                )
            )
        ),
    )
    # port_type(port): the net's type when a connection fixed it, else what the node derives
    elem_root = L.call("root_type", L.first(e.fld(e.v("__n"), "element")))

    def wrap_ref(ctor):
        return L.block(
            "__b" + ctor,
            e.let("__rt", L.call("root_type", L.first(e.fld(e.v("__n"), "element")))),
            e.if_else(
                L.empty(e.v("__rt")),
                e.v("__rt"),
                L.new_list(
                    L.ut("ptype"),
                    ptype(e, L, "data", p("ref", ref_of(e, L, ctor, L.call("ptype_ref", L.first(e.v("__rt")))))),
                ),
            ),
        )

    none_t = L.new_list(L.ut("ptype"))
    L.func(
        top,
        "port_type",
        port_t,
        opt_pt,
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__net", L.call("net_of", e.v("arg"))),
                e.if_only(L.nonempty(e.fld(e.v("__net"), "type")), e.mb.return_to("m", e.fld(e.v("__net"), "type"))),
                e.if_only(e.not_(e.eq(e.fld(e.v("arg"), "name"), e.s("output"))), e.mb.return_to("m", none_t)),
                e.let("__n", e.fld(e.v("arg"), "node")),
                e.mb.return_to(
                    "m",
                    match_kind(
                        e,
                        e.v("__n"),
                        "__k",
                        none_t,
                        p(
                            "int",
                            L.block(
                                "__bi",
                                e.let("__in", L.call("net_of", L.call("port_named", e.v("__n"), e.s("input")))),
                                e.if_else(
                                    L.empty(e.fld(e.v("__in"), "type")),
                                    none_t,
                                    L.block(
                                        "__bi2",
                                        e.let(
                                            "__bits",
                                            e.match_of(
                                                L.first(e.fld(e.v("__in"), "type")),
                                                "__it",
                                                L.panic(
                                                    e.s("int "),
                                                    e.fld(e.v("__n"), "id"),
                                                    e.s(" input must be bytes or bits"),
                                                ),
                                                p(
                                                    "bytes",
                                                    L.block(
                                                        "__bb",
                                                        e.if_only(
                                                            e.mb.operator_gt(e.fld(e.v("__it"), "n"), e.int_of(8)),
                                                            L.panic(
                                                                e.s("int "),
                                                                e.fld(e.v("__n"), "id"),
                                                                e.s(" input is more than 8 bytes"),
                                                            ),
                                                        ),
                                                        L.call(
                                                            "ptype_width",
                                                            e.mb.operator_mul(e.fld(e.v("__it"), "n"), e.int_of(8)),
                                                        ),
                                                    ),
                                                ),
                                                p("bits", L.call("ptype_width", e.fld(e.v("__it"), "n"))),
                                            ),
                                        ),
                                        L.new_list(
                                            L.ut("ptype"),
                                            ptype(
                                                e,
                                                L,
                                                "data",
                                                p(
                                                    "ref",
                                                    ref_of(
                                                        e,
                                                        L,
                                                        "int",
                                                        e.rec(
                                                            p("signed", e.fld(e.v("__k"), "signed")),
                                                            p("bits", e.v("__bits")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        p("array", wrap_ref("list")),
                        p("option", wrap_ref("option")),
                        p("sized", elem_root),
                        p("captured", elem_root),
                        p("at", elem_root),
                        p("scan_back", elem_root),
                        p("call", L.call("root_type", e.fld(e.v("__k"), "procedure"))),
                    ),
                ),
            ),
        ),
    )
    L.func(
        top,
        "resolved_type",
        port_t,
        L.UT("ptype"),
        e.seq(
            e.let("__t", L.call("port_type", e.v("arg"))),
            e.if_only(
                L.empty(e.v("__t")),
                L.panic(
                    e.s("port "), L.call("port_full_name", e.v("arg")), e.s(" has no type; it was never connected")
                ),
            ),
            e.ret(L.first(e.v("__t"))),
        ),
    )
    # inputs_of(node) / contexts_of(node): a custom-like node's input ports (in creation order), split by role
    for name, want_ctx in [("inputs_of", False), ("contexts_of", True)]:
        is_ctx = e.eq(e.fld(e.v("__p"), "role"), e.int_of(ROLE_READER))
        L.func(
            top,
            name,
            node_t,
            e.list_type(port_t),
            e.seq(
                e.let("__out", L.new_list(L.rt("port"))),
                e.foreach(
                    e.fld(e.v("arg"), "ports"),
                    "__p",
                    e.if_only(
                        L.and_(e.fld(e.v("__p"), "input"), is_ctx if want_ctx else e.not_(is_ctx)),
                        e.push(e.v("__out"), e.v("__p")),
                    ),
                ),
                e.ret(e.v("__out")),
            ),
        )


def _nets(e, L, top):
    port_t = L.T("port")
    net_t = L.T("net")
    # role((port, write)): writer (it produces the net's value in the pass) or reader
    L.func(
        top,
        "role",
        e.tup(port_t, L.bool_t()),
        L.int_t(),
        e.seq(
            e.let("__p", L.argn(0)),
            e.ret(
                e.if_else(
                    e.not_(e.eq(e.fld(e.v("__p"), "role"), e.int_of(ROLE_NONE))),
                    e.fld(e.v("__p"), "role"),
                    e.if_else(
                        e.eq(e.fld(e.v("__p"), "input"), L.argn(1)),
                        e.int_of(ROLE_WRITER),
                        e.int_of(ROLE_READER),
                    ),
                )
            ),
        ),
    )
    # writers((net, write)): the ports producing the net's value in the pass, without those a higher priority
    # writer in the same or an enclosing scope makes redundant; priority: derived first, then outer scopes, then
    # creation order
    key = e.mb.operator_add(
        e.mb.operator_mul(e.if_else(e.fld(e.v("__w"), "derived"), e.int_of(0), e.int_of(1)), e.int_of(1 << 28)),
        e.mb.operator_add(
            e.mb.operator_mul(L.length(L.call("ancestry", e.fld(e.v("__w"), "node", "scope"))), e.int_of(1 << 20)),
            e.fld(e.v("__w"), "seq"),
        ),
    )
    L.func(
        top,
        "writers",
        e.tup(net_t, L.bool_t()),
        e.list_type(port_t),
        e.seq(
            # insertion by key
            e.let("__all", L.new_list(L.rt("port"))),
            e.let("__keys", L.new_list(L.int_t())),
            e.foreach(
                e.fld(L.argn(0), "ports"),
                "__w",
                e.if_only(
                    e.eq(L.call("role", e.v("__w"), L.argn(1)), e.int_of(ROLE_WRITER)),
                    e.seq(
                        e.let("__k", key),
                        e.let("__pos", e.rec(p("v", L.length(e.v("__all"))))),
                        L.for_range(
                            "__l",
                            "__i",
                            L.length(e.v("__all")),
                            e.if_only(
                                L.and_(
                                    e.eq(e.fld(e.v("__pos"), "v"), L.length(e.v("__all"))),
                                    e.mb.operator_gt(L.get(e.v("__keys"), e.v("__i")), e.v("__k")),
                                ),
                                e.mb.set(e.fld(e.v("__pos"), "v"), e.v("__i")),
                            ),
                        ),
                        # shift up from the insertion point
                        e.push(e.v("__all"), e.v("__w")),
                        e.push(e.v("__keys"), e.v("__k")),
                        e.let("__j", e.mb.operator_sub(L.length(e.v("__all")), e.int_of(1))),
                        L.while_(
                            "__l2",
                            e.mb.operator_gt(e.v("__j"), e.fld(e.v("__pos"), "v")),
                            L.set_at(
                                e.v("__all"),
                                e.v("__j"),
                                L.get(e.v("__all"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                            ),
                            L.set_at(
                                e.v("__keys"),
                                e.v("__j"),
                                L.get(e.v("__keys"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                            ),
                            e.mb.set(e.v("__j"), e.mb.operator_sub(e.v("__j"), e.int_of(1))),
                        ),
                        L.set_at(e.v("__all"), e.fld(e.v("__pos"), "v"), e.v("__w")),
                        L.set_at(e.v("__keys"), e.fld(e.v("__pos"), "v"), e.v("__k")),
                    ),
                ),
            ),
            e.let("__out", L.new_list(L.rt("port"))),
            e.foreach(
                e.v("__all"),
                "__w",
                e.seq(
                    *L.any_(
                        "__skip",
                        e.v("__out"),
                        "__w2",
                        L.call("is_anc", e.fld(e.v("__w2"), "node", "scope"), e.fld(e.v("__w"), "node", "scope")),
                    ),
                    e.if_only(e.not_(e.fld(e.v("__skip"), "v")), e.push(e.v("__out"), e.v("__w"))),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # overriding((net, write, port)): for a derived writer the winners skipped, those it must agree with
    L.func(
        top,
        "overriding",
        e.tup(net_t, L.bool_t(), port_t),
        e.list_type(port_t),
        e.seq(
            e.let("__win", L.call("writers", L.argn(0), L.argn(1))),
            e.let("__out", L.new_list(L.rt("port"))),
            *L.any_("__is", e.v("__win"), "__w", L.same(e.v("__w"), L.argn(2))),
            e.if_only(
                e.not_(e.fld(e.v("__is"), "v")),
                e.foreach(
                    e.v("__win"),
                    "__w",
                    e.if_only(
                        L.call("is_anc", e.fld(e.v("__w"), "node", "scope"), e.fld(L.argn(2), "node", "scope")),
                        e.push(e.v("__out"), e.v("__w")),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # readers((net, write)): the ports consuming the net's value in the pass, in creation order (a net's ports
    # are kept in creation order)
    L.func(
        top,
        "readers",
        e.tup(net_t, L.bool_t()),
        e.list_type(port_t),
        e.seq(
            e.let("__out", L.new_list(L.rt("port"))),
            e.foreach(
                e.fld(L.argn(0), "ports"),
                "__r",
                e.if_only(
                    e.eq(L.call("role", e.v("__r"), L.argn(1)), e.int_of(ROLE_READER)), e.push(e.v("__out"), e.v("__r"))
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # owner(net): the scope holding the net's value: the common ancestor of its ports' scopes
    L.func(
        top,
        "owner",
        net_t,
        L.T("scope"),
        e.seq(
            e.let("__at", e.rec(p("s", e.fld(L.first(e.fld(e.v("arg"), "ports")), "node", "scope")))),
            e.foreach(
                e.fld(e.v("arg"), "ports"),
                "__p",
                e.mb.set(
                    e.fld(e.v("__at"), "s"),
                    L.call("common", e.fld(e.v("__at"), "s"), e.fld(e.v("__p"), "node", "scope")),
                ),
            ),
            e.ret(e.fld(e.v("__at"), "s")),
        ),
    )
    # assign_mode((port, write)): what a writer port's assignment does in the pass: 1 stores the value, 0 nothing
    # (a higher priority writer produces it), 2 checks the value against the one stored (a derived writer that
    # lost, when writing: two derived values must agree)
    L.func(
        top,
        "assign_mode",
        e.tup(port_t, L.bool_t()),
        L.int_t(),
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__net", L.call("net_of", L.argn(0))),
                *L.any_("__w", L.call("writers", e.v("__net"), L.argn(1)), "__x", L.same(e.v("__x"), L.argn(0))),
                e.if_only(e.fld(e.v("__w"), "v"), e.mb.return_to("m", e.int_of(1))),
                e.if_only(
                    L.and_(
                        L.and_(L.argn(1), e.fld(L.argn(0), "derived")),
                        L.nonempty(L.call("overriding", e.v("__net"), L.argn(1), L.argn(0))),
                    ),
                    e.mb.return_to("m", e.int_of(2)),
                ),
                e.mb.return_to("m", e.int_of(0)),
            ),
        ),
    )
    L.func(
        top,
        "net_describe",
        net_t,
        L.str_t(),
        e.seq(
            e.let("__names", L.new_list(L.str_t())),
            e.foreach(e.fld(e.v("arg"), "ports"), "__p", e.push(e.v("__names"), L.call("port_full_name", e.v("__p")))),
            e.ret(e.join(e.v("__names"), ", ")),
        ),
    )


def _derivable(e, L, top):
    """`port_derivable(port)`: the port's type follows from its node's other ports (see `port_type`)."""
    L.func(
        top,
        "port_derivable",
        L.T("port"),
        L.bool_t(),
        e.seq(
            e.ret(
                L.and_(
                    e.eq(e.fld(e.v("arg"), "name"), e.s("output")),
                    is_kind(
                        e,
                        L,
                        e.fld(e.v("arg"), "node"),
                        "int",
                        "array",
                        "option",
                        "sized",
                        "captured",
                        "at",
                        "scan_back",
                        "call",
                    ),
                )
            )
        ),
    )


def _connect(e, L, top):
    """`connect((a, b))`: one output and one input port share a value from then on (their nets merge)."""
    port_t = L.T("port")
    a_, b_ = L.argn(0), L.argn(1)
    out, inp = e.v("__out"), e.v("__inp")
    name = lambda x: L.call("port_full_name", x)  # noqa: E731
    pt_none = L.new_list(L.ut("ptype"))

    def check_accepts(port, other_type, other):
        return e.if_only(
            e.not_(L.call("accepts", e.fld(port, "cons"), other_type)),
            L.panic(
                e.s("port "),
                name(port),
                e.s(" accepts "),
                L.call("cons_text", e.fld(port, "cons")),
                e.s(" but "),
                name(other),
                e.s(" has type "),
                L.call("ptype_text", other_type),
            ),
        )

    L.func(
        top,
        "connect",
        e.tup(port_t, port_t),
        None,
        e.mb.labeled(
            "m",
            e.seq(
                e.if_only(
                    e.eq(e.fld(a_, "input"), e.fld(b_, "input")),
                    L.panic(
                        e.s("connect requires one output port and one input port, but "),
                        name(a_),
                        e.s(" and "),
                        name(b_),
                        e.s(" are both "),
                        e.if_else(e.fld(a_, "input"), e.dstr("inputs"), e.dstr("outputs")),
                    ),
                ),
                e.let("__out", e.if_else(e.fld(a_, "input"), b_, a_)),
                e.let("__inp", e.if_else(e.fld(a_, "input"), a_, b_)),
                e.let("__so", e.fld(out, "node", "scope")),
                e.let("__si", e.fld(inp, "node", "scope")),
                e.if_only(
                    e.not_(L.call("can_share", e.v("__so"), e.v("__si"))),
                    e.seq(
                        e.let("__c", L.call("common", e.v("__so"), e.v("__si"))),
                        *[
                            e.if_only(
                                L.and_(
                                    L.call("crosses", e.fld(x, "node", "scope"), e.v("__c")),
                                    e.not_(e.eq(e.fld(x, "role"), e.int_of(ROLE_READER))),
                                ),
                                L.panic(
                                    e.s("ports "),
                                    name(out),
                                    e.s(" and "),
                                    name(inp),
                                    e.s(
                                        " are in scopes that can't share values (array elements can't exchange values"
                                        " with the outside, except through context ports which only read the value)"
                                    ),
                                ),
                            )
                            for x in [out, inp]
                        ],
                    ),
                ),
                # a port whose type follows from the node's other ports (an int's output from its input, a nesting
                # node's from its element's root, a call's from the procedure's) is typed by them, never by what it
                # is connected to
                *[
                    e.if_only(
                        L.and_(L.call("port_derivable", x), L.empty(L.call("port_type", x))),
                        L.panic(
                            e.s("port "),
                            name(x),
                            e.s(" has no type yet; connect the inputs of a node before its outputs"),
                        ),
                    )
                    for x in [out, inp]
                ],
                e.let("__to", L.call("port_type", out)),
                e.let("__ti", L.call("port_type", inp)),
                e.let("__t", e.rec(p("v", pt_none))),
                e.if_else(
                    L.nonempty(e.v("__to")),
                    e.if_else(
                        L.nonempty(e.v("__ti")),
                        e.seq(
                            e.let("__x", L.first(e.v("__to"))),
                            e.let("__y", L.first(e.v("__ti"))),
                            e.mb.set(e.fld(e.v("__t"), "v"), L.call("ptype_meet", e.v("__x"), e.v("__y"))),
                            e.if_only(
                                L.empty(e.fld(e.v("__t"), "v")),
                                L.panic(
                                    e.s("type mismatch: "),
                                    name(out),
                                    e.s(" is "),
                                    L.call("ptype_text", e.v("__x")),
                                    e.s(" but "),
                                    name(inp),
                                    e.s(" is "),
                                    L.call("ptype_text", e.v("__y")),
                                ),
                            ),
                        ),
                        e.seq(
                            check_accepts(inp, L.first(e.v("__to")), out),
                            e.mb.set(e.fld(e.v("__t"), "v"), e.v("__to")),
                        ),
                    ),
                    e.if_else(
                        L.nonempty(e.v("__ti")),
                        e.seq(
                            check_accepts(out, L.first(e.v("__ti")), inp),
                            e.mb.set(e.fld(e.v("__t"), "v"), e.v("__ti")),
                        ),
                        L.panic(
                            e.s("neither "),
                            name(out),
                            e.s(" nor "),
                            name(inp),
                            e.s(" has a known type yet; connect the inputs of a node before its outputs"),
                        ),
                    ),
                ),
                e.let("__na", L.call("net_of", out)),
                e.let("__nb", L.call("net_of", inp)),
                e.if_only(L.same(e.v("__na"), e.v("__nb")), e.mb.return_label("m")),
                # the merged net's ports in creation order
                e.let("__ports", L.new_list(L.rt("port"))),
                e.let("__ia", e.rec(p("v", e.int_of(0)))),
                e.let("__ib", e.rec(p("v", e.int_of(0)))),
                e.let("__pa", e.fld(e.v("__na"), "ports")),
                e.let("__pb", e.fld(e.v("__nb"), "ports")),
                L.while_(
                    "__l",
                    L.or_(
                        e.mb.operator_lt(e.fld(e.v("__ia"), "v"), L.length(e.v("__pa"))),
                        e.mb.operator_lt(e.fld(e.v("__ib"), "v"), L.length(e.v("__pb"))),
                    ),
                    e.if_else(
                        L.or_(
                            e.mb.operator_ge(e.fld(e.v("__ib"), "v"), L.length(e.v("__pb"))),
                            L.and_(
                                e.mb.operator_lt(e.fld(e.v("__ia"), "v"), L.length(e.v("__pa"))),
                                e.mb.operator_lt(
                                    e.fld(L.get(e.v("__pa"), e.fld(e.v("__ia"), "v")), "seq"),
                                    e.fld(L.get(e.v("__pb"), e.fld(e.v("__ib"), "v")), "seq"),
                                ),
                            ),
                        ),
                        e.seq(
                            e.push(e.v("__ports"), L.get(e.v("__pa"), e.fld(e.v("__ia"), "v"))),
                            e.incr(e.fld(e.v("__ia"), "v")),
                        ),
                        e.seq(
                            e.push(e.v("__ports"), L.get(e.v("__pb"), e.fld(e.v("__ib"), "v"))),
                            e.incr(e.fld(e.v("__ib"), "v")),
                        ),
                    ),
                ),
                e.let(
                    "__store",
                    e.match_of(
                        e.fld(e.v("__na"), "store"),
                        "__sa",
                        e.match_of(
                            e.fld(e.v("__nb"), "store"),
                            "__sb",
                            L.panic(
                                e.s("can't connect "),
                                name(out),
                                e.s(" and "),
                                name(inp),
                                e.s(": both are serial ranges; use an intermediate node"),
                            ),
                            p("var", e.fld(e.v("__na"), "store")),
                        ),
                        p("var", e.fld(e.v("__nb"), "store")),
                    ),
                ),
                e.let(
                    "__net",
                    L.mk(
                        "net",
                        p("uid", L.uniq()),
                        p("ports", e.v("__ports")),
                        p("type", e.fld(e.v("__t"), "v")),
                        p("store", e.v("__store")),
                    ),
                ),
                e.foreach(e.v("__ports"), "__p", L.set_at(e.fld(e.v("__p"), "net"), e.int_of(0), e.v("__net"))),
            ),
        ),
    )
    # ptype_meet((a, b)): the type of a net joining values of the two types, none when they cannot meet: equal
    # types, or a serial range's bytes or bits with the data type it is read as (a fixed run of bytes is a
    # `bytes` value, a bit field the unsigned int carrying it): the net keeps the serial type
    L.func(
        top,
        "ptype_meet",
        e.tup(L.UT("ptype"), L.UT("ptype")),
        e.list_type(L.UT("ptype")),
        e.mb.labeled(
            "m",
            e.seq(
                e.if_only(
                    e.eq(L.call("ptype_text", a_), L.call("ptype_text", b_)),
                    e.mb.return_to("m", L.new_list(L.ut("ptype"), a_)),
                ),
                *[
                    e.match_of(
                        x,
                        "__s",
                        e.seq(),
                        *[
                            p(
                                tag,
                                e.match_of(
                                    y,
                                    "__d",
                                    e.seq(),
                                    p(
                                        "data",
                                        e.if_only(
                                            e.eq(
                                                e.call(e.lower(e.fld(e.v("tm"), "ref_text")), L.call("ptype_ref", x)),
                                                L.call("ptype_text", y),
                                            ),
                                            e.mb.return_to("m", L.new_list(L.ut("ptype"), x)),
                                        ),
                                    ),
                                ),
                            )
                            for tag in ["bytes", "bits"]
                        ],
                    )
                    for x, y in [(a_, b_), (b_, a_)]
                ],
                e.mb.return_to("m", L.new_list(L.ut("ptype"))),
            ),
        ),
    )
    L.func(
        top,
        "cons_text",
        L.UT("cons"),
        L.str_t(),
        e.seq(
            e.ret(
                e.match_of(
                    e.v("arg"),
                    "__c",
                    None,
                    p("any", e.dstr("any type")),
                    p("any_int", e.dstr("any integer")),
                    p("bytes_or_bits", e.dstr("a fixed byte array or bit field")),
                    p("exact", L.call("ptype_text", e.fld(e.v("__c"), "t"))),
                )
            )
        ),
    )


FUNCTIONS += ["ptype_meet", "cons_text", "port_derivable"]
