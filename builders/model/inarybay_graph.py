"""inarybay.atz, part one: the graph's records and unions, and the graph primitives (ids, scopes, nodes, ports,
nets, `connect`). See inarybay.py for the module's description."""

from ..eco_mb import entry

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


def _spec_type(builder, L, spec):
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
        return builder.field(builder.use("tm"), "handle", "type")
    if spec == "ref":
        return builder.field(builder.use("tm"), "ref", "type")
    if spec == "value":
        return builder.module_builder.eval_value()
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


def records(builder, L, top):
    """Declares every record and union (so any may name any), then gives them their fields and variants."""
    for name in RECORDS:
        L.record(top, name)
    for uname, prefix, variants in UNIONS:
        L.union(top, uname)
        for tag in variants:
            L.record(top, prefix + "_" + tag)
    lst = lambda n: builder.list_type(L.T(n))  # noqa: E731
    opt = lambda t_: builder.call(builder.module_builder.types_option(), t_)  # noqa: E731
    tm = lambda *xs: builder.field(builder.use("tm"), *xs)  # noqa: E731
    L.impl(
        top,
        "schema",
        entry("uid", L.unique_t()),
        entry("seq", builder.list_type(L.int_t())),
        entry("tops", lst("scope")),
        entry("procs", lst("scope")),
    )
    L.impl(top, "config", entry("prefix", L.str_t()), entry("read", L.bool_t()), entry("write", L.bool_t()))
    L.impl(
        top,
        "scope",
        entry("id", L.str_t()),
        entry("uid", L.unique_t()),
        entry("schema", L.T("schema")),
        entry("seq", builder.list_type(L.int_t())),
        entry("config", opt(L.T("config"))),
        entry("parent", lst("parent")),
        entry("nodes", lst("node")),
        entry("serial_nodes", lst("node")),
        entry("root", lst("port")),
        entry("ids", builder.list_type(L.str_t())),
        entry("procedure", L.bool_t()),
        entry("params", lst("param")),
    )
    L.impl(
        top,
        "parent",
        entry("scope", L.T("scope")),
        entry("node", L.T("node")),
        entry("escapable", L.bool_t()),
        entry("isolated", L.bool_t()),
    )
    L.impl(top, "param", entry("name", L.str_t()), entry("port", L.T("port")))
    L.impl(
        top,
        "node",
        entry("id", L.str_t()),
        entry("uid", L.unique_t()),
        entry("seq", L.int_t()),
        entry("scope", L.T("scope")),
        entry("serial", L.bool_t()),
        entry("ports", lst("port")),
        entry("kind", L.UT("kind")),
        entry("element", lst("scope")),
        entry("variants", lst("variant")),
        entry("default", lst("default")),
        entry("subs", lst("sub")),
        entry("fields", lst("objfield")),
    )
    L.impl(
        top,
        "port",
        entry("uid", L.unique_t()),
        entry("seq", L.int_t()),
        entry("node", L.T("node")),
        entry("name", L.str_t()),
        entry("input", L.bool_t()),
        entry("cons", L.UT("cons")),
        entry("role", L.int_t()),
        entry("derived", L.bool_t()),
        entry("net", lst("net")),
    )
    L.impl(
        top,
        "net",
        entry("uid", L.unique_t()),
        entry("ports", lst("port")),
        entry("type", builder.list_type(L.UT("ptype"))),
        entry("store", L.UT("store")),
    )
    L.impl(
        top,
        "variant",
        entry("variant", tm("variant", "type")),
        entry("tag", L.UT("constv")),
        entry("element", lst("scope")),
    )
    L.impl(
        top,
        "default",
        entry("variant", tm("variant", "type")),
        entry("dummy", L.T("node")),
        entry("element", L.T("scope")),
    )
    L.impl(top, "sub", entry("start", L.int_t()), entry("len", L.int_t()), entry("port", L.T("port")))
    L.impl(top, "objfield", entry("field", tm("field", "type")), entry("port", L.T("port")))
    L.impl(
        top,
        "range",
        entry("node", L.T("node")),
        entry("cursor", builder.list_type(L.int_t())),
        entry("msb", L.bool_t()),
    )
    for uname, prefix, variants in UNIONS:
        for tag, fields in variants.items():
            L.impl(top, prefix + "_" + tag, *[entry(name, _spec_type(builder, L, spec)) for name, spec in fields])
            L.variant(top, uname, tag, prefix + "_" + tag)


def kind(builder, L, tag, *fields):
    """A node kind value, in a body."""
    return L.uv("kind", tag, L.mk("k_" + tag, *fields))


def ptype(builder, L, tag, *fields):
    return L.uv("ptype", tag, L.mk("pt_" + tag, *fields))


def cons(builder, L, tag, *fields):
    return L.uv("cons", tag, L.mk("cn_" + tag, *fields))


def store(builder, L, tag, *fields):
    return L.uv("store", tag, L.mk("st_" + tag, *fields))


def match_kind(builder, node, bind, fallback, *cases):
    return builder.match_of(builder.field(node, "kind"), bind, fallback, *cases)


def is_kind(builder, L, node, *tags):
    """Whether the node's kind is one of `tags`."""
    return builder.match_of(builder.field(node, "kind"), "__ik", L.false(), *[entry(tag, L.true()) for tag in tags])


def ref_of(builder, L, name, *args):
    """A themodel ref constructor call, in a body."""
    r = builder.lower(builder.field(builder.use("tm"), "ref"))
    if not args:
        return builder.call(builder.field(r, name), builder.tuple())
    return builder.call(builder.field(r, name), args[0])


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


def functions(builder, L, top):
    _strings(builder, L, top)
    _scopes(builder, L, top)
    _ports(builder, L, top)
    _nets(builder, L, top)
    _derivable(builder, L, top)
    _connect(builder, L, top)


def _strings(builder, L, top):
    a0, a1 = L.argn(0), L.argn(1)
    L.func(
        top,
        "str_bytes",
        L.str_t(),
        L.ubytes_t(),
        builder.sequence(
            builder.let("__out", L.new_list(L.ubyte_t())),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "__sb",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__sb"), "wrap", L.ubyte_t())),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    def match_at(hay, needle, at, label):
        """Statements setting `__m` to whether `needle` occurs in `hay` at `at` (spliced: a binding is local to its
        sequence)."""
        return [
            builder.let("__m", builder.record(entry("v", L.true()))),
            L.for_range(
                label,
                "__j",
                L.length(needle),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            L.get(hay, builder.module_builder.operator_add(at, builder.use("__j"))),
                            L.get(needle, builder.use("__j")),
                        )
                    ),
                    builder.module_builder.set(builder.field(builder.use("__m"), "v"), L.false()),
                ),
            ),
        ]

    pair = builder.tuple(L.ubytes_t(), L.ubytes_t())
    L.func(
        top,
        "seq_has",
        pair,
        L.bool_t(),
        builder.sequence(
            builder.let("__found", builder.record(entry("v", L.false()))),
            builder.let("__last", builder.module_builder.operator_sub(L.length(a0), L.length(a1))),
            L.for_range(
                "__l",
                "__i",
                builder.module_builder.operator_add(builder.use("__last"), builder.int_of(1)),
                *match_at(a0, a1, builder.use("__i"), "__l2"),
                builder.if_only(
                    builder.field(builder.use("__m"), "v"),
                    builder.module_builder.set(builder.field(builder.use("__found"), "v"), L.true()),
                ),
            ),
            builder.return_(builder.field(builder.use("__found"), "v")),
        ),
    )
    L.func(
        top,
        "seq_ends",
        pair,
        L.bool_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__at", builder.module_builder.operator_sub(L.length(a0), L.length(a1))),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__at"), builder.int_of(0)),
                    builder.module_builder.return_to("m", L.false()),
                ),
                *match_at(a0, a1, builder.use("__at"), "__l"),
                builder.module_builder.return_to("m", builder.field(builder.use("__m"), "v")),
            ),
        ),
    )
    L.func(
        top,
        "seq_starts",
        pair,
        L.bool_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_lt(L.length(a0), L.length(a1)),
                    builder.module_builder.return_to("m", L.false()),
                ),
                *match_at(a0, a1, builder.int_of(0), "__l"),
                builder.module_builder.return_to("m", builder.field(builder.use("__m"), "v")),
            ),
        ),
    )


def _scopes(builder, L, top):
    scope_t = L.T("scope")
    a0, a1 = L.argn(0), L.argn(1)
    L.func(
        top,
        "next_seq",
        scope_t,
        L.int_t(),
        builder.sequence(
            builder.let("__cell", L.arg("seq")),
            builder.let("__v", L.first(builder.use("__cell"))),
            L.set_at(
                builder.use("__cell"),
                builder.int_of(0),
                builder.module_builder.operator_add(builder.use("__v"), builder.int_of(1)),
            ),
            builder.return_(builder.use("__v")),
        ),
    )
    # take_id((scope, id)): ids are unique within the chain of scopes that can share values; a user id holds no
    # double underscore (reserved for generated ids) unless it is one of the internal suffixes
    internal = ["__serial", "__scope", "__rust_root", "__tag", "__stop"]
    idb = L.call("str_bytes", a1)
    L.func(
        top,
        "take_id",
        builder.tuple(scope_t, L.str_t()),
        None,
        builder.sequence(
            builder.let("__b", idb),
            builder.if_only(
                L.call("seq_has", builder.use("__b"), L.call("str_bytes", builder.string("__"))),
                builder.sequence(
                    builder.let(
                        "__ok",
                        builder.record(
                            entry(
                                "v",
                                L.call(
                                    "seq_starts", builder.use("__b"), L.call("str_bytes", builder.string("param__"))
                                ),
                            )
                        ),
                    ),
                    *[
                        builder.if_only(
                            L.call("seq_ends", builder.use("__b"), L.call("str_bytes", builder.string(suffix))),
                            builder.module_builder.set(builder.field(builder.use("__ok"), "v"), L.true()),
                        )
                        for suffix in internal
                    ],
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__ok"), "v")),
                        L.panic(
                            builder.string("id "),
                            a1,
                            builder.string(" contains a double underscore, which is reserved for generated ids"),
                        ),
                    ),
                ),
            ),
            builder.let("__at", builder.record(entry("s", a0), entry("go", L.true()))),
            L.while_(
                "__l",
                builder.field(builder.use("__at"), "go"),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "ids"),
                    "__x",
                    builder.if_only(
                        builder.equal(builder.use("__x"), a1),
                        L.panic(
                            builder.string("id "),
                            a1,
                            builder.string(" already used in scope "),
                            builder.field(builder.use("__at"), "s", "id"),
                        ),
                    ),
                ),
                builder.module_builder.set(builder.field(builder.use("__at"), "go"), L.false()),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "parent"),
                    "__p",
                    builder.if_only(
                        builder.field(builder.use("__p"), "escapable"),
                        builder.sequence(
                            builder.module_builder.set(
                                builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                            ),
                            builder.module_builder.set(builder.field(builder.use("__at"), "go"), L.true()),
                        ),
                    ),
                ),
            ),
            builder.push(builder.field(a0, "ids"), a1),
        ),
    )
    # ancestry(scope): the scope, then its parents up to the top
    L.func(
        top,
        "ancestry",
        scope_t,
        builder.list_type(scope_t),
        builder.sequence(
            builder.let("__out", L.new_list(L.rt("scope"), builder.use("arg"))),
            builder.let("__at", builder.record(entry("s", builder.use("arg")), entry("go", L.true()))),
            L.while_(
                "__l",
                builder.field(builder.use("__at"), "go"),
                builder.module_builder.set(builder.field(builder.use("__at"), "go"), L.false()),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "parent"),
                    "__p",
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.field(builder.use("__p"), "scope")),
                        builder.module_builder.set(
                            builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                        ),
                        builder.module_builder.set(builder.field(builder.use("__at"), "go"), L.true()),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # is_anc((a, b)): a is b or one of b's ancestors
    L.func(
        top,
        "is_anc",
        builder.tuple(scope_t, scope_t),
        L.bool_t(),
        builder.sequence(
            *L.any_("__r", L.call("ancestry", a1), "__s", L.same(builder.use("__s"), a0)),
            builder.return_(builder.field(builder.use("__r"), "v")),
        ),
    )
    # common((a, b)): the nearest scope that is an ancestor (or self) of both
    L.func(
        top,
        "common",
        builder.tuple(scope_t, scope_t),
        scope_t,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__ob", L.call("ancestry", a1)),
                builder.foreach(
                    L.call("ancestry", a0),
                    "__s",
                    builder.foreach(
                        builder.use("__ob"),
                        "__o",
                        builder.if_only(
                            L.same(builder.use("__o"), builder.use("__s")),
                            builder.module_builder.return_to("m", builder.use("__s")),
                        ),
                    ),
                ),
                L.panic(
                    builder.string("scopes "),
                    builder.field(a0, "id"),
                    builder.string(" and "),
                    builder.field(a1, "id"),
                    builder.string(
                        " are in different top level scopes or procedures; values enter procedures through parameters"
                    ),
                ),
            ),
        ),
    )
    # crosses((s, upto)): a boundary that values cannot cross (an array element's) lies between s and its ancestor
    L.func(
        top,
        "crosses",
        builder.tuple(scope_t, scope_t),
        L.bool_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__at", builder.record(entry("s", a0))),
                L.while_(
                    "__l",
                    builder.not_(L.same(builder.field(builder.use("__at"), "s"), a1)),
                    builder.let("__p", L.first(builder.field(builder.use("__at"), "s", "parent"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__p"), "escapable")),
                        builder.module_builder.return_to("m", L.true()),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                    ),
                ),
                builder.module_builder.return_to("m", L.false()),
            ),
        ),
    )
    L.func(
        top,
        "can_share",
        builder.tuple(scope_t, scope_t),
        L.bool_t(),
        builder.sequence(
            builder.let("__c", L.call("common", a0, a1)),
            builder.return_(
                L.and_(
                    builder.not_(L.call("crosses", a0, builder.use("__c"))),
                    builder.not_(L.call("crosses", a1, builder.use("__c"))),
                )
            ),
        ),
    )
    # exclusive((a, b)): the scopes are in different variants of one enum (so at most one of them runs)
    child_of = [
        builder.let("__o", L.new_list(L.rt("parent"))),
        builder.let("__at", builder.record(entry("s", builder.use("__start")), entry("go", L.true()))),
        L.while_(
            "__l",
            L.and_(
                builder.field(builder.use("__at"), "go"),
                builder.not_(L.same(builder.field(builder.use("__at"), "s"), builder.use("__c"))),
            ),
            builder.let("__p", L.first(builder.field(builder.use("__at"), "s", "parent"))),
            builder.if_else(
                L.same(builder.field(builder.use("__p"), "scope"), builder.use("__c")),
                builder.sequence(
                    builder.push(builder.use("__o"), builder.use("__p")),
                    builder.module_builder.set(builder.field(builder.use("__at"), "go"), L.false()),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                ),
            ),
        ),
    ]
    L.func(
        top,
        "exclusive",
        builder.tuple(scope_t, scope_t),
        L.bool_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__c", L.call("common", a0, a1)),
                builder.let("__start", a0),
                *child_of,
                builder.let("__pa", builder.use("__o")),
                builder.module_builder.set(builder.use("__start"), a1),
                *child_of,
                builder.let("__pb", builder.use("__o")),
                builder.if_only(L.empty(builder.use("__pa")), builder.module_builder.return_to("m", L.false())),
                builder.if_only(L.empty(builder.use("__pb")), builder.module_builder.return_to("m", L.false())),
                builder.let("__x", L.first(builder.use("__pa"))),
                builder.let("__y", L.first(builder.use("__pb"))),
                builder.module_builder.return_to(
                    "m",
                    L.and_(
                        L.same(builder.field(builder.use("__x"), "node"), builder.field(builder.use("__y"), "node")),
                        builder.field(builder.use("__x"), "escapable"),
                    ),
                ),
            ),
        ),
    )
    # new_scope((schema, id, config, seq)): a scope taking its id and its serial id
    L.func(
        top,
        "new_scope",
        builder.tuple(
            L.T("schema"),
            L.str_t(),
            builder.call(builder.module_builder.types_option(), L.T("config")),
            builder.list_type(L.int_t()),
        ),
        scope_t,
        builder.sequence(
            builder.let(
                "__s",
                L.mk(
                    "scope",
                    entry("id", L.argn(1)),
                    entry("uid", L.uniq()),
                    entry("schema", L.argn(0)),
                    entry("seq", L.argn(3)),
                    entry("config", L.argn(2)),
                    entry("parent", L.new_list(L.rt("parent"))),
                    entry("nodes", L.new_list(L.rt("node"))),
                    entry("serial_nodes", L.new_list(L.rt("node"))),
                    entry("root", L.new_list(L.rt("port"))),
                    entry("ids", L.new_list(L.str_t())),
                    entry("procedure", L.false()),
                    entry("params", L.new_list(L.rt("param"))),
                ),
            ),
            L.call("take_id", builder.use("__s"), L.argn(1)),
            L.call("take_id", builder.use("__s"), builder.concatenate(L.argn(1), builder.string("__serial"))),
            builder.return_(builder.use("__s")),
        ),
    )
    # sub_scope({scope, id, node, escapable, isolated, take}): a scope nested in `scope` by the nesting node;
    # `take`: the parent takes the nested scope's id too
    L.func(
        top,
        "sub_scope",
        builder.record(
            entry("scope", scope_t),
            entry("id", L.str_t()),
            entry("node", L.T("node")),
            entry("escapable", L.bool_t()),
            entry("isolated", L.bool_t()),
            entry("take", L.bool_t()),
        ),
        scope_t,
        builder.sequence(
            builder.let(
                "__s",
                L.call(
                    "new_scope", L.arg("scope", "schema"), L.arg("id"), L.none(L.rt("config")), L.arg("scope", "seq")
                ),
            ),
            builder.push(
                builder.field(builder.use("__s"), "parent"),
                L.mk(
                    "parent",
                    entry("scope", L.arg("scope")),
                    entry("node", L.arg("node")),
                    entry("escapable", L.arg("escapable")),
                    entry("isolated", L.arg("isolated")),
                ),
            ),
            builder.if_only(L.arg("take"), L.call("take_id", L.arg("scope"), L.arg("id"))),
            builder.return_(builder.use("__s")),
        ),
    )
    # new_node({scope, id, serial, kind, internal}): a node registered in the scope (user ids hold no `__`;
    # generated ones must)
    L.func(
        top,
        "new_node",
        builder.record(
            entry("scope", scope_t),
            entry("id", L.str_t()),
            entry("serial", L.bool_t()),
            entry("kind", L.UT("kind")),
            entry("internal", L.bool_t()),
        ),
        L.T("node"),
        builder.sequence(
            builder.let(
                "__dbl", L.call("seq_has", L.call("str_bytes", L.arg("id")), L.call("str_bytes", builder.string("__")))
            ),
            builder.if_else(
                L.arg("internal"),
                builder.if_only(
                    builder.not_(builder.use("__dbl")),
                    L.panic(builder.string("internal node id "), L.arg("id"), builder.string(" must hold __")),
                ),
                builder.if_only(
                    builder.use("__dbl"),
                    L.panic(
                        L.arg("id"),
                        builder.string(" contains a double underscore, which is reserved for generated ids"),
                    ),
                ),
            ),
            L.call("take_id", L.arg("scope"), L.arg("id")),
            builder.let(
                "__n",
                L.mk(
                    "node",
                    entry("id", L.arg("id")),
                    entry("uid", L.uniq()),
                    entry("seq", L.call("next_seq", L.arg("scope"))),
                    entry("scope", L.arg("scope")),
                    entry("serial", L.arg("serial")),
                    entry("ports", L.new_list(L.rt("port"))),
                    entry("kind", L.arg("kind")),
                    entry("element", L.new_list(L.rt("scope"))),
                    entry("variants", L.new_list(L.rt("variant"))),
                    entry("default", L.new_list(L.rt("default"))),
                    entry("subs", L.new_list(L.rt("sub"))),
                    entry("fields", L.new_list(L.rt("objfield"))),
                ),
            ),
            builder.if_only(L.arg("serial"), builder.push(L.arg("scope", "serial_nodes"), builder.use("__n"))),
            builder.push(L.arg("scope", "nodes"), builder.use("__n")),
            builder.return_(builder.use("__n")),
        ),
    )
    # nested(node): the scopes nested in the node: an enum's variant scopes (the default's last), an element
    L.func(
        top,
        "nested",
        L.T("node"),
        builder.list_type(scope_t),
        builder.sequence(
            builder.let("__out", L.new_list(L.rt("scope"))),
            builder.foreach(
                builder.field(builder.use("arg"), "element"),
                "__s",
                builder.push(builder.use("__out"), builder.use("__s")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "variants"),
                "__v",
                builder.foreach(
                    builder.field(builder.use("__v"), "element"),
                    "__s",
                    builder.push(builder.use("__out"), builder.use("__s")),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "default"),
                "__d",
                builder.push(builder.use("__out"), builder.field(builder.use("__d"), "element")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )


def _ports(builder, L, top):
    node_t = L.T("node")
    port_t = L.T("port")
    opt_pt = builder.list_type(L.UT("ptype"))
    # new_port({node, name, input, cons, type, store, role, derived}): a port in a net of its own (`type`: zero or
    # one ptype; `store`: where the net's value lives)
    L.func(
        top,
        "new_port",
        builder.record(
            entry("node", node_t),
            entry("name", L.str_t()),
            entry("input", L.bool_t()),
            entry("cons", L.UT("cons")),
            entry("type", opt_pt),
            entry("store", L.UT("store")),
            entry("role", L.int_t()),
            entry("derived", L.bool_t()),
        ),
        port_t,
        builder.sequence(
            builder.let("__nets", L.new_list(L.rt("net"))),
            builder.let(
                "__p",
                L.mk(
                    "port",
                    entry("uid", L.uniq()),
                    entry("seq", L.call("next_seq", L.arg("node", "scope"))),
                    entry("node", L.arg("node")),
                    entry("name", L.arg("name")),
                    entry("input", L.arg("input")),
                    entry("cons", L.arg("cons")),
                    entry("role", L.arg("role")),
                    entry("derived", L.arg("derived")),
                    entry("net", builder.use("__nets")),
                ),
            ),
            builder.push(
                builder.use("__nets"),
                L.mk(
                    "net",
                    entry("uid", L.uniq()),
                    entry("ports", L.new_list(L.rt("port"), builder.use("__p"))),
                    entry("type", L.arg("type")),
                    entry("store", L.arg("store")),
                ),
            ),
            builder.push(L.arg("node", "ports"), builder.use("__p")),
            builder.return_(builder.use("__p")),
        ),
    )
    # port_named((node, name)): the node's port of that name
    L.func(
        top,
        "port_named",
        builder.tuple(node_t, L.str_t()),
        port_t,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.foreach(
                    builder.field(L.argn(0), "ports"),
                    "__p",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("__p"), "name"), L.argn(1)),
                        builder.module_builder.return_to("m", builder.use("__p")),
                    ),
                ),
                L.panic(
                    builder.string("node "), builder.field(L.argn(0), "id"), builder.string(" has no port "), L.argn(1)
                ),
            ),
        ),
    )
    L.func(
        top,
        "net_of",
        port_t,
        L.T("net"),
        builder.sequence(builder.return_(L.first(builder.field(builder.use("arg"), "net")))),
    )
    L.func(
        top,
        "port_full_name",
        port_t,
        L.str_t(),
        builder.sequence(
            builder.return_(
                builder.concatenate(
                    builder.field(builder.use("arg"), "node", "id"),
                    builder.string("."),
                    builder.field(builder.use("arg"), "name"),
                )
            )
        ),
    )
    # root_port(scope): the input of the scope's root node (panics without one)
    L.func(
        top,
        "root_port",
        L.T("scope"),
        port_t,
        builder.sequence(
            builder.if_only(
                L.empty(builder.field(builder.use("arg"), "root")),
                L.panic(
                    builder.string("scope "),
                    builder.field(builder.use("arg"), "id"),
                    builder.string(" has no rust root"),
                ),
            ),
            builder.return_(L.first(builder.field(builder.use("arg"), "root"))),
        ),
    )
    # root_type(scope): the type of the scope's root, if it has one and it is known
    L.func(
        top,
        "root_type",
        L.T("scope"),
        opt_pt,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    L.empty(builder.field(builder.use("arg"), "root")),
                    L.new_list(L.ut("ptype")),
                    L.call("port_type", L.first(builder.field(builder.use("arg"), "root"))),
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
        builder.sequence(
            builder.return_(
                builder.if_else(
                    builder.module_builder.operator_le(builder.use("arg"), builder.int_of(8)),
                    builder.int_of(8),
                    builder.if_else(
                        builder.module_builder.operator_le(builder.use("arg"), builder.int_of(16)),
                        builder.int_of(16),
                        builder.if_else(
                            builder.module_builder.operator_le(builder.use("arg"), builder.int_of(32)),
                            builder.int_of(32),
                            builder.int_of(64),
                        ),
                    ),
                )
            )
        ),
    )
    L.func(
        top,
        "ptype_ref",
        L.UT("ptype"),
        builder.field(builder.use("tm"), "ref", "type"),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__t",
                    None,
                    entry("bytes", ref_of(builder, L, "bytes")),
                    entry(
                        "bits",
                        ref_of(
                            builder,
                            L,
                            "int",
                            builder.record(
                                entry("signed", L.false()),
                                entry("bits", L.call("ptype_width", builder.field(builder.use("__t"), "n"))),
                            ),
                        ),
                    ),
                    entry("data", builder.field(builder.use("__t"), "ref")),
                )
            )
        ),
    )
    L.func(
        top,
        "ptype_text",
        L.UT("ptype"),
        L.str_t(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__t",
                    None,
                    entry(
                        "bytes",
                        builder.concatenate(
                            builder.string("bytes("),
                            builder.to_string(builder.field(builder.use("__t"), "n")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "bits",
                        builder.concatenate(
                            builder.to_string(builder.field(builder.use("__t"), "n")), builder.string(" bits")
                        ),
                    ),
                    entry(
                        "data",
                        builder.call(
                            builder.lower(builder.field(builder.use("tm"), "ref_text")),
                            builder.field(builder.use("__t"), "ref"),
                        ),
                    ),
                )
            )
        ),
    )
    # accepts((cons, ptype))
    L.func(
        top,
        "accepts",
        builder.tuple(L.UT("cons"), L.UT("ptype")),
        L.bool_t(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    L.argn(0),
                    "__c",
                    None,
                    entry("any", L.true()),
                    entry(
                        "any_int",
                        builder.match_of(
                            L.argn(1),
                            "__t",
                            L.false(),
                            entry(
                                "data",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.field(builder.use("__t"), "ref"), "view"),
                                    "__rv",
                                    L.false(),
                                    entry("int", L.true()),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "bytes_or_bits",
                        builder.match_of(
                            L.argn(1), "__t", L.false(), entry("bytes", L.true()), entry("bits", L.true())
                        ),
                    ),
                    entry(
                        "exact",
                        builder.equal(
                            L.call("ptype_text", builder.field(builder.use("__c"), "t")),
                            L.call("ptype_text", L.argn(1)),
                        ),
                    ),
                )
            )
        ),
    )
    # port_type(port): the net's type when a connection fixed it, else what the node derives
    elem_root = L.call("root_type", L.first(builder.field(builder.use("__n"), "element")))

    def wrap_ref(ctor):
        return L.block(
            "__b" + ctor,
            builder.let("__rt", L.call("root_type", L.first(builder.field(builder.use("__n"), "element")))),
            builder.if_else(
                L.empty(builder.use("__rt")),
                builder.use("__rt"),
                L.new_list(
                    L.ut("ptype"),
                    ptype(
                        builder,
                        L,
                        "data",
                        entry("ref", ref_of(builder, L, ctor, L.call("ptype_ref", L.first(builder.use("__rt"))))),
                    ),
                ),
            ),
        )

    none_t = L.new_list(L.ut("ptype"))
    L.func(
        top,
        "port_type",
        port_t,
        opt_pt,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__net", L.call("net_of", builder.use("arg"))),
                builder.if_only(
                    L.nonempty(builder.field(builder.use("__net"), "type")),
                    builder.module_builder.return_to("m", builder.field(builder.use("__net"), "type")),
                ),
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use("arg"), "name"), builder.string("output"))),
                    builder.module_builder.return_to("m", none_t),
                ),
                builder.let("__n", builder.field(builder.use("arg"), "node")),
                builder.module_builder.return_to(
                    "m",
                    match_kind(
                        builder,
                        builder.use("__n"),
                        "__k",
                        none_t,
                        entry(
                            "int",
                            L.block(
                                "__bi",
                                builder.let(
                                    "__in",
                                    L.call("net_of", L.call("port_named", builder.use("__n"), builder.string("input"))),
                                ),
                                builder.if_else(
                                    L.empty(builder.field(builder.use("__in"), "type")),
                                    none_t,
                                    L.block(
                                        "__bi2",
                                        builder.let(
                                            "__bits",
                                            builder.match_of(
                                                L.first(builder.field(builder.use("__in"), "type")),
                                                "__it",
                                                L.panic(
                                                    builder.string("int "),
                                                    builder.field(builder.use("__n"), "id"),
                                                    builder.string(" input must be bytes or bits"),
                                                ),
                                                entry(
                                                    "bytes",
                                                    L.block(
                                                        "__bb",
                                                        builder.if_only(
                                                            builder.module_builder.operator_gt(
                                                                builder.field(builder.use("__it"), "n"),
                                                                builder.int_of(8),
                                                            ),
                                                            L.panic(
                                                                builder.string("int "),
                                                                builder.field(builder.use("__n"), "id"),
                                                                builder.string(" input is more than 8 bytes"),
                                                            ),
                                                        ),
                                                        L.call(
                                                            "ptype_width",
                                                            builder.module_builder.operator_mul(
                                                                builder.field(builder.use("__it"), "n"),
                                                                builder.int_of(8),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                                entry(
                                                    "bits",
                                                    L.call("ptype_width", builder.field(builder.use("__it"), "n")),
                                                ),
                                            ),
                                        ),
                                        L.new_list(
                                            L.ut("ptype"),
                                            ptype(
                                                builder,
                                                L,
                                                "data",
                                                entry(
                                                    "ref",
                                                    ref_of(
                                                        builder,
                                                        L,
                                                        "int",
                                                        builder.record(
                                                            entry(
                                                                "signed", builder.field(builder.use("__k"), "signed")
                                                            ),
                                                            entry("bits", builder.use("__bits")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        entry("array", wrap_ref("list")),
                        entry("option", wrap_ref("option")),
                        entry("sized", elem_root),
                        entry("captured", elem_root),
                        entry("at", elem_root),
                        entry("scan_back", elem_root),
                        entry("call", L.call("root_type", builder.field(builder.use("__k"), "procedure"))),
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
        builder.sequence(
            builder.let("__t", L.call("port_type", builder.use("arg"))),
            builder.if_only(
                L.empty(builder.use("__t")),
                L.panic(
                    builder.string("port "),
                    L.call("port_full_name", builder.use("arg")),
                    builder.string(" has no type; it was never connected"),
                ),
            ),
            builder.return_(L.first(builder.use("__t"))),
        ),
    )
    # inputs_of(node) / contexts_of(node): a custom-like node's input ports (in creation order), split by role
    for name, want_ctx in [("inputs_of", False), ("contexts_of", True)]:
        is_ctx = builder.equal(builder.field(builder.use("__p"), "role"), builder.int_of(ROLE_READER))
        L.func(
            top,
            name,
            node_t,
            builder.list_type(port_t),
            builder.sequence(
                builder.let("__out", L.new_list(L.rt("port"))),
                builder.foreach(
                    builder.field(builder.use("arg"), "ports"),
                    "__p",
                    builder.if_only(
                        L.and_(
                            builder.field(builder.use("__p"), "input"), is_ctx if want_ctx else builder.not_(is_ctx)
                        ),
                        builder.push(builder.use("__out"), builder.use("__p")),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )


def _nets(builder, L, top):
    port_t = L.T("port")
    net_t = L.T("net")
    # role((port, write)): writer (it produces the net's value in the pass) or reader
    L.func(
        top,
        "role",
        builder.tuple(port_t, L.bool_t()),
        L.int_t(),
        builder.sequence(
            builder.let("__p", L.argn(0)),
            builder.return_(
                builder.if_else(
                    builder.not_(builder.equal(builder.field(builder.use("__p"), "role"), builder.int_of(ROLE_NONE))),
                    builder.field(builder.use("__p"), "role"),
                    builder.if_else(
                        builder.equal(builder.field(builder.use("__p"), "input"), L.argn(1)),
                        builder.int_of(ROLE_WRITER),
                        builder.int_of(ROLE_READER),
                    ),
                )
            ),
        ),
    )
    # writers((net, write)): the ports producing the net's value in the pass, without those a higher priority
    # writer in the same or an enclosing scope makes redundant; priority: derived first, then outer scopes, then
    # creation order
    key = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(
            builder.if_else(builder.field(builder.use("__w"), "derived"), builder.int_of(0), builder.int_of(1)),
            builder.int_of(1 << 28),
        ),
        builder.module_builder.operator_add(
            builder.module_builder.operator_mul(
                L.length(L.call("ancestry", builder.field(builder.use("__w"), "node", "scope"))),
                builder.int_of(1 << 20),
            ),
            builder.field(builder.use("__w"), "seq"),
        ),
    )
    L.func(
        top,
        "writers",
        builder.tuple(net_t, L.bool_t()),
        builder.list_type(port_t),
        builder.sequence(
            # insertion by key
            builder.let("__all", L.new_list(L.rt("port"))),
            builder.let("__keys", L.new_list(L.int_t())),
            builder.foreach(
                builder.field(L.argn(0), "ports"),
                "__w",
                builder.if_only(
                    builder.equal(L.call("role", builder.use("__w"), L.argn(1)), builder.int_of(ROLE_WRITER)),
                    builder.sequence(
                        builder.let("__k", key),
                        builder.let("__pos", builder.record(entry("v", L.length(builder.use("__all"))))),
                        L.for_range(
                            "__l",
                            "__i",
                            L.length(builder.use("__all")),
                            builder.if_only(
                                L.and_(
                                    builder.equal(
                                        builder.field(builder.use("__pos"), "v"), L.length(builder.use("__all"))
                                    ),
                                    builder.module_builder.operator_gt(
                                        L.get(builder.use("__keys"), builder.use("__i")), builder.use("__k")
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__pos"), "v"), builder.use("__i")
                                ),
                            ),
                        ),
                        # shift up from the insertion point
                        builder.push(builder.use("__all"), builder.use("__w")),
                        builder.push(builder.use("__keys"), builder.use("__k")),
                        builder.let(
                            "__j",
                            builder.module_builder.operator_sub(L.length(builder.use("__all")), builder.int_of(1)),
                        ),
                        L.while_(
                            "__l2",
                            builder.module_builder.operator_gt(
                                builder.use("__j"), builder.field(builder.use("__pos"), "v")
                            ),
                            L.set_at(
                                builder.use("__all"),
                                builder.use("__j"),
                                L.get(
                                    builder.use("__all"),
                                    builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                ),
                            ),
                            L.set_at(
                                builder.use("__keys"),
                                builder.use("__j"),
                                L.get(
                                    builder.use("__keys"),
                                    builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                ),
                            ),
                            builder.module_builder.set(
                                builder.use("__j"),
                                builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                            ),
                        ),
                        L.set_at(builder.use("__all"), builder.field(builder.use("__pos"), "v"), builder.use("__w")),
                        L.set_at(builder.use("__keys"), builder.field(builder.use("__pos"), "v"), builder.use("__k")),
                    ),
                ),
            ),
            builder.let("__out", L.new_list(L.rt("port"))),
            builder.foreach(
                builder.use("__all"),
                "__w",
                builder.sequence(
                    *L.any_(
                        "__skip",
                        builder.use("__out"),
                        "__w2",
                        L.call(
                            "is_anc",
                            builder.field(builder.use("__w2"), "node", "scope"),
                            builder.field(builder.use("__w"), "node", "scope"),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__skip"), "v")),
                        builder.push(builder.use("__out"), builder.use("__w")),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # overriding((net, write, port)): for a derived writer the winners skipped, those it must agree with
    L.func(
        top,
        "overriding",
        builder.tuple(net_t, L.bool_t(), port_t),
        builder.list_type(port_t),
        builder.sequence(
            builder.let("__win", L.call("writers", L.argn(0), L.argn(1))),
            builder.let("__out", L.new_list(L.rt("port"))),
            *L.any_("__is", builder.use("__win"), "__w", L.same(builder.use("__w"), L.argn(2))),
            builder.if_only(
                builder.not_(builder.field(builder.use("__is"), "v")),
                builder.foreach(
                    builder.use("__win"),
                    "__w",
                    builder.if_only(
                        L.call(
                            "is_anc",
                            builder.field(builder.use("__w"), "node", "scope"),
                            builder.field(L.argn(2), "node", "scope"),
                        ),
                        builder.push(builder.use("__out"), builder.use("__w")),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # readers((net, write)): the ports consuming the net's value in the pass, in creation order (a net's ports
    # are kept in creation order)
    L.func(
        top,
        "readers",
        builder.tuple(net_t, L.bool_t()),
        builder.list_type(port_t),
        builder.sequence(
            builder.let("__out", L.new_list(L.rt("port"))),
            builder.foreach(
                builder.field(L.argn(0), "ports"),
                "__r",
                builder.if_only(
                    builder.equal(L.call("role", builder.use("__r"), L.argn(1)), builder.int_of(ROLE_READER)),
                    builder.push(builder.use("__out"), builder.use("__r")),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # owner(net): the scope holding the net's value: the common ancestor of its ports' scopes
    L.func(
        top,
        "owner",
        net_t,
        L.T("scope"),
        builder.sequence(
            builder.let(
                "__at",
                builder.record(
                    entry("s", builder.field(L.first(builder.field(builder.use("arg"), "ports")), "node", "scope"))
                ),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "ports"),
                "__p",
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"),
                    L.call(
                        "common",
                        builder.field(builder.use("__at"), "s"),
                        builder.field(builder.use("__p"), "node", "scope"),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("__at"), "s")),
        ),
    )
    # assign_mode((port, write)): what a writer port's assignment does in the pass: 1 stores the value, 0 nothing
    # (a higher priority writer produces it), 2 checks the value against the one stored (a derived writer that
    # lost, when writing: two derived values must agree)
    L.func(
        top,
        "assign_mode",
        builder.tuple(port_t, L.bool_t()),
        L.int_t(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__net", L.call("net_of", L.argn(0))),
                *L.any_(
                    "__w",
                    L.call("writers", builder.use("__net"), L.argn(1)),
                    "__x",
                    L.same(builder.use("__x"), L.argn(0)),
                ),
                builder.if_only(
                    builder.field(builder.use("__w"), "v"), builder.module_builder.return_to("m", builder.int_of(1))
                ),
                builder.if_only(
                    L.and_(
                        L.and_(L.argn(1), builder.field(L.argn(0), "derived")),
                        L.nonempty(L.call("overriding", builder.use("__net"), L.argn(1), L.argn(0))),
                    ),
                    builder.module_builder.return_to("m", builder.int_of(2)),
                ),
                builder.module_builder.return_to("m", builder.int_of(0)),
            ),
        ),
    )
    L.func(
        top,
        "net_describe",
        net_t,
        L.str_t(),
        builder.sequence(
            builder.let("__names", L.new_list(L.str_t())),
            builder.foreach(
                builder.field(builder.use("arg"), "ports"),
                "__p",
                builder.push(builder.use("__names"), L.call("port_full_name", builder.use("__p"))),
            ),
            builder.return_(builder.join(builder.use("__names"), ", ")),
        ),
    )


def _derivable(builder, L, top):
    """`port_derivable(port)`: the port's type follows from its node's other ports (see `port_type`)."""
    L.func(
        top,
        "port_derivable",
        L.T("port"),
        L.bool_t(),
        builder.sequence(
            builder.return_(
                L.and_(
                    builder.equal(builder.field(builder.use("arg"), "name"), builder.string("output")),
                    is_kind(
                        builder,
                        L,
                        builder.field(builder.use("arg"), "node"),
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


def _connect(builder, L, top):
    """`connect((a, b))`: one output and one input port share a value from then on (their nets merge)."""
    port_t = L.T("port")
    a_, b_ = L.argn(0), L.argn(1)
    out, inp = builder.use("__out"), builder.use("__inp")
    name = lambda x: L.call("port_full_name", x)  # noqa: E731
    pt_none = L.new_list(L.ut("ptype"))

    def check_accepts(port, other_type, other):
        return builder.if_only(
            builder.not_(L.call("accepts", builder.field(port, "cons"), other_type)),
            L.panic(
                builder.string("port "),
                name(port),
                builder.string(" accepts "),
                L.call("cons_text", builder.field(port, "cons")),
                builder.string(" but "),
                name(other),
                builder.string(" has type "),
                L.call("ptype_text", other_type),
            ),
        )

    L.func(
        top,
        "connect",
        builder.tuple(port_t, port_t),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.equal(builder.field(a_, "input"), builder.field(b_, "input")),
                    L.panic(
                        builder.string("connect requires one output port and one input port, but "),
                        name(a_),
                        builder.string(" and "),
                        name(b_),
                        builder.string(" are both "),
                        builder.if_else(
                            builder.field(a_, "input"),
                            builder.string_constant("inputs"),
                            builder.string_constant("outputs"),
                        ),
                    ),
                ),
                builder.let("__out", builder.if_else(builder.field(a_, "input"), b_, a_)),
                builder.let("__inp", builder.if_else(builder.field(a_, "input"), a_, b_)),
                builder.let("__so", builder.field(out, "node", "scope")),
                builder.let("__si", builder.field(inp, "node", "scope")),
                builder.if_only(
                    builder.not_(L.call("can_share", builder.use("__so"), builder.use("__si"))),
                    builder.sequence(
                        builder.let("__c", L.call("common", builder.use("__so"), builder.use("__si"))),
                        *[
                            builder.if_only(
                                L.and_(
                                    L.call("crosses", builder.field(x, "node", "scope"), builder.use("__c")),
                                    builder.not_(builder.equal(builder.field(x, "role"), builder.int_of(ROLE_READER))),
                                ),
                                L.panic(
                                    builder.string("ports "),
                                    name(out),
                                    builder.string(" and "),
                                    name(inp),
                                    builder.string(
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
                    builder.if_only(
                        L.and_(L.call("port_derivable", x), L.empty(L.call("port_type", x))),
                        L.panic(
                            builder.string("port "),
                            name(x),
                            builder.string(" has no type yet; connect the inputs of a node before its outputs"),
                        ),
                    )
                    for x in [out, inp]
                ],
                builder.let("__to", L.call("port_type", out)),
                builder.let("__ti", L.call("port_type", inp)),
                builder.let("__t", builder.record(entry("v", pt_none))),
                builder.if_else(
                    L.nonempty(builder.use("__to")),
                    builder.if_else(
                        L.nonempty(builder.use("__ti")),
                        builder.sequence(
                            builder.let("__x", L.first(builder.use("__to"))),
                            builder.let("__y", L.first(builder.use("__ti"))),
                            builder.module_builder.set(
                                builder.field(builder.use("__t"), "v"),
                                L.call("ptype_meet", builder.use("__x"), builder.use("__y")),
                            ),
                            builder.if_only(
                                L.empty(builder.field(builder.use("__t"), "v")),
                                L.panic(
                                    builder.string("type mismatch: "),
                                    name(out),
                                    builder.string(" is "),
                                    L.call("ptype_text", builder.use("__x")),
                                    builder.string(" but "),
                                    name(inp),
                                    builder.string(" is "),
                                    L.call("ptype_text", builder.use("__y")),
                                ),
                            ),
                        ),
                        builder.sequence(
                            check_accepts(inp, L.first(builder.use("__to")), out),
                            builder.module_builder.set(builder.field(builder.use("__t"), "v"), builder.use("__to")),
                        ),
                    ),
                    builder.if_else(
                        L.nonempty(builder.use("__ti")),
                        builder.sequence(
                            check_accepts(out, L.first(builder.use("__ti")), inp),
                            builder.module_builder.set(builder.field(builder.use("__t"), "v"), builder.use("__ti")),
                        ),
                        L.panic(
                            builder.string("neither "),
                            name(out),
                            builder.string(" nor "),
                            name(inp),
                            builder.string(" has a known type yet; connect the inputs of a node before its outputs"),
                        ),
                    ),
                ),
                builder.let("__na", L.call("net_of", out)),
                builder.let("__nb", L.call("net_of", inp)),
                builder.if_only(
                    L.same(builder.use("__na"), builder.use("__nb")), builder.module_builder.return_label("m")
                ),
                # the merged net's ports in creation order
                builder.let("__ports", L.new_list(L.rt("port"))),
                builder.let("__ia", builder.record(entry("v", builder.int_of(0)))),
                builder.let("__ib", builder.record(entry("v", builder.int_of(0)))),
                builder.let("__pa", builder.field(builder.use("__na"), "ports")),
                builder.let("__pb", builder.field(builder.use("__nb"), "ports")),
                L.while_(
                    "__l",
                    L.or_(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("__ia"), "v"), L.length(builder.use("__pa"))
                        ),
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("__ib"), "v"), L.length(builder.use("__pb"))
                        ),
                    ),
                    builder.if_else(
                        L.or_(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("__ib"), "v"), L.length(builder.use("__pb"))
                            ),
                            L.and_(
                                builder.module_builder.operator_lt(
                                    builder.field(builder.use("__ia"), "v"), L.length(builder.use("__pa"))
                                ),
                                builder.module_builder.operator_lt(
                                    builder.field(
                                        L.get(builder.use("__pa"), builder.field(builder.use("__ia"), "v")), "seq"
                                    ),
                                    builder.field(
                                        L.get(builder.use("__pb"), builder.field(builder.use("__ib"), "v")), "seq"
                                    ),
                                ),
                            ),
                        ),
                        builder.sequence(
                            builder.push(
                                builder.use("__ports"),
                                L.get(builder.use("__pa"), builder.field(builder.use("__ia"), "v")),
                            ),
                            builder.increment(builder.field(builder.use("__ia"), "v")),
                        ),
                        builder.sequence(
                            builder.push(
                                builder.use("__ports"),
                                L.get(builder.use("__pb"), builder.field(builder.use("__ib"), "v")),
                            ),
                            builder.increment(builder.field(builder.use("__ib"), "v")),
                        ),
                    ),
                ),
                builder.let(
                    "__store",
                    builder.match_of(
                        builder.field(builder.use("__na"), "store"),
                        "__sa",
                        builder.match_of(
                            builder.field(builder.use("__nb"), "store"),
                            "__sb",
                            L.panic(
                                builder.string("can't connect "),
                                name(out),
                                builder.string(" and "),
                                name(inp),
                                builder.string(": both are serial ranges; use an intermediate node"),
                            ),
                            entry("var", builder.field(builder.use("__na"), "store")),
                        ),
                        entry("var", builder.field(builder.use("__nb"), "store")),
                    ),
                ),
                builder.let(
                    "__net",
                    L.mk(
                        "net",
                        entry("uid", L.uniq()),
                        entry("ports", builder.use("__ports")),
                        entry("type", builder.field(builder.use("__t"), "v")),
                        entry("store", builder.use("__store")),
                    ),
                ),
                builder.foreach(
                    builder.use("__ports"),
                    "__p",
                    L.set_at(builder.field(builder.use("__p"), "net"), builder.int_of(0), builder.use("__net")),
                ),
            ),
        ),
    )
    # ptype_meet((a, b)): the type of a net joining values of the two types, none when they cannot meet: equal
    # types, or a serial range's bytes or bits with the data type it is read as (a fixed run of bytes is a
    # `bytes` value, a bit field the unsigned int carrying it): the net keeps the serial type
    L.func(
        top,
        "ptype_meet",
        builder.tuple(L.UT("ptype"), L.UT("ptype")),
        builder.list_type(L.UT("ptype")),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.equal(L.call("ptype_text", a_), L.call("ptype_text", b_)),
                    builder.module_builder.return_to("m", L.new_list(L.ut("ptype"), a_)),
                ),
                *[
                    builder.match_of(
                        x,
                        "__s",
                        builder.sequence(),
                        *[
                            entry(
                                tag,
                                builder.match_of(
                                    y,
                                    "__d",
                                    builder.sequence(),
                                    entry(
                                        "data",
                                        builder.if_only(
                                            builder.equal(
                                                builder.call(
                                                    builder.lower(builder.field(builder.use("tm"), "ref_text")),
                                                    L.call("ptype_ref", x),
                                                ),
                                                L.call("ptype_text", y),
                                            ),
                                            builder.module_builder.return_to("m", L.new_list(L.ut("ptype"), x)),
                                        ),
                                    ),
                                ),
                            )
                            for tag in ["bytes", "bits"]
                        ],
                    )
                    for x, y in [(a_, b_), (b_, a_)]
                ],
                builder.module_builder.return_to("m", L.new_list(L.ut("ptype"))),
            ),
        ),
    )
    L.func(
        top,
        "cons_text",
        L.UT("cons"),
        L.str_t(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__c",
                    None,
                    entry("any", builder.string_constant("any type")),
                    entry("any_int", builder.string_constant("any integer")),
                    entry("bytes_or_bits", builder.string_constant("a fixed byte array or bit field")),
                    entry("exact", L.call("ptype_text", builder.field(builder.use("__c"), "t"))),
                )
            )
        ),
    )


FUNCTIONS += ["ptype_meet", "cons_text", "port_derivable"]
