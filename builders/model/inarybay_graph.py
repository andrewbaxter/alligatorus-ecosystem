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

PORT_TYPES = {"bytes": [("n", "int")], "bits": [("n", "int")], "data": [("ref", "ref")]}
CONSTRAINTS = {"any": [], "any_int": [], "bytes_or_bits": [], "exact": [("t", "ptype")]}
STORES = {
    "var": [],
    "slice": [("seg", "node"), ("seg_len", "int"), ("start", "int"), ("len", "int")],
    "bits": [("seg", "node"), ("start_bit", "int"), ("bits", "int"), ("msb", "bool")],
}
CONSTANT_VALUES = {"int": [("v", "long")], "bool": [("v", "bool")], "str": [("v", "str")], "bytes": [("v", "ubytes")]}

# port roles
ROLE_NONE = 0
ROLE_WRITER = 1
ROLE_READER = 2


def _spec_type(builder, library, spec):
    if spec == "int":
        return library.int_type()
    if spec == "long":
        return library.long_type()
    if spec == "bool":
        return library.bool_type()
    if spec == "str":
        return library.string_type()
    if spec == "ubytes":
        return library.ubytes_type()
    if spec == "handle":
        return builder.field(builder.use("tm"), "handle", "type")
    if spec == "ref":
        return builder.field(builder.use("tm"), "ref", "type")
    if spec == "value":
        return builder.module_builder.eval_value()
    if spec == "scope":
        return library.record_type("scope")
    if spec == "node":
        return library.record_type("node")
    if spec == "ptype":
        return library.union_type("ptype")
    if spec == "constv":
        return library.union_type("constv")
    raise ValueError(spec)


UNIONS = [("kind", "k", KINDS), ("ptype", "pt", PORT_TYPES), ("cons", "cn", CONSTRAINTS), ("store", "st", STORES)]
UNIONS.append(("constv", "cv", CONSTANT_VALUES))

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


def records(builder, library, top):
    """Declares every record and union (so any may name any), then gives them their fields and variants."""
    for name in RECORDS:
        library.record(top, name)
    for union_name, prefix, variants in UNIONS:
        library.union(top, union_name)
        for tag in variants:
            library.record(top, prefix + "_" + tag)

    def record_list(name):
        return builder.list_type(library.record_type(name))

    def option_of(type_):
        return builder.call(builder.module_builder.types_option(), type_)

    def themodel_field(*keys):
        return builder.field(builder.use("tm"), *keys)

    library.implement(
        top,
        "schema",
        entry("uid", library.unique_type()),
        entry("seq", builder.list_type(library.int_type())),
        entry("tops", record_list("scope")),
        entry("procs", record_list("scope")),
    )
    library.implement(
        top,
        "config",
        entry("prefix", library.string_type()),
        entry("read", library.bool_type()),
        entry("write", library.bool_type()),
    )
    library.implement(
        top,
        "scope",
        entry("id", library.string_type()),
        entry("uid", library.unique_type()),
        entry("schema", library.record_type("schema")),
        entry("seq", builder.list_type(library.int_type())),
        entry("config", option_of(library.record_type("config"))),
        entry("parent", record_list("parent")),
        entry("nodes", record_list("node")),
        entry("serial_nodes", record_list("node")),
        entry("root", record_list("port")),
        entry("ids", builder.list_type(library.string_type())),
        entry("procedure", library.bool_type()),
        entry("params", record_list("param")),
    )
    library.implement(
        top,
        "parent",
        entry("scope", library.record_type("scope")),
        entry("node", library.record_type("node")),
        entry("escapable", library.bool_type()),
        entry("isolated", library.bool_type()),
    )
    library.implement(top, "param", entry("name", library.string_type()), entry("port", library.record_type("port")))
    library.implement(
        top,
        "node",
        entry("id", library.string_type()),
        entry("uid", library.unique_type()),
        entry("seq", library.int_type()),
        entry("scope", library.record_type("scope")),
        entry("serial", library.bool_type()),
        entry("ports", record_list("port")),
        entry("kind", library.union_type("kind")),
        entry("element", record_list("scope")),
        entry("variants", record_list("variant")),
        entry("default", record_list("default")),
        entry("subs", record_list("sub")),
        entry("fields", record_list("objfield")),
    )
    library.implement(
        top,
        "port",
        entry("uid", library.unique_type()),
        entry("seq", library.int_type()),
        entry("node", library.record_type("node")),
        entry("name", library.string_type()),
        entry("input", library.bool_type()),
        entry("cons", library.union_type("cons")),
        entry("role", library.int_type()),
        entry("derived", library.bool_type()),
        entry("net", record_list("net")),
    )
    library.implement(
        top,
        "net",
        entry("uid", library.unique_type()),
        entry("ports", record_list("port")),
        entry("type", builder.list_type(library.union_type("ptype"))),
        entry("store", library.union_type("store")),
    )
    library.implement(
        top,
        "variant",
        entry("variant", themodel_field("variant", "type")),
        entry("tag", library.union_type("constv")),
        entry("element", record_list("scope")),
    )
    library.implement(
        top,
        "default",
        entry("variant", themodel_field("variant", "type")),
        entry("dummy", library.record_type("node")),
        entry("element", library.record_type("scope")),
    )
    library.implement(
        top,
        "sub",
        entry("start", library.int_type()),
        entry("len", library.int_type()),
        entry("port", library.record_type("port")),
    )
    library.implement(
        top, "objfield", entry("field", themodel_field("field", "type")), entry("port", library.record_type("port"))
    )
    library.implement(
        top,
        "range",
        entry("node", library.record_type("node")),
        entry("cursor", builder.list_type(library.int_type())),
        entry("msb", library.bool_type()),
    )
    for union_name, prefix, variants in UNIONS:
        for tag, fields in variants.items():
            library.implement(
                top, prefix + "_" + tag, *[entry(name, _spec_type(builder, library, spec)) for name, spec in fields]
            )
            library.variant(top, union_name, tag, prefix + "_" + tag)


def kind(builder, library, tag, *fields):
    """A node kind value, in a body."""
    return library.union_value("kind", tag, library.make("k_" + tag, *fields))


def port_type_value(builder, library, tag, *fields):
    return library.union_value("ptype", tag, library.make("pt_" + tag, *fields))


def constraint(builder, library, tag, *fields):
    return library.union_value("cons", tag, library.make("cn_" + tag, *fields))


def store(builder, library, tag, *fields):
    return library.union_value("store", tag, library.make("st_" + tag, *fields))


def match_kind(builder, node, bind, fallback, *cases):
    return builder.match_of(builder.field(node, "kind"), bind, fallback, *cases)


def is_kind(builder, library, node, *tags):
    """Whether the node's kind is one of `tags`."""
    return builder.match_of(
        builder.field(node, "kind"), "__ik", library.false(), *[entry(tag, library.true()) for tag in tags]
    )


def ref_of(builder, library, name, *arguments):
    """A themodel ref constructor call, in a body."""
    refs = builder.lower(builder.field(builder.use("tm"), "ref"))
    if not arguments:
        return builder.call(builder.field(refs, name), builder.tuple())
    return builder.call(builder.field(refs, name), arguments[0])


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


def functions(builder, library, top):
    _strings(builder, library, top)
    _scopes(builder, library, top)
    _ports(builder, library, top)
    _nets(builder, library, top)
    _derivable(builder, library, top)
    _connect(builder, library, top)


def _strings(builder, library, top):
    first, second = library.argument_element(0), library.argument_element(1)
    library.define_function(
        top,
        "str_bytes",
        library.string_type(),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(library.ubyte_type())),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "__sb",
                builder.push(
                    builder.use("__out"), builder.call_method(builder.use("__sb"), "wrap", library.ubyte_type())
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    def match_at(hay, needle, at, label):
        """Statements setting `__m` to whether `needle` occurs in `hay` at `at` (spliced: a binding is local to its
        sequence)."""
        return [
            builder.let("__m", builder.record(entry("v", library.true()))),
            library.for_range(
                label,
                "__j",
                library.length(needle),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            library.get(hay, builder.module_builder.operator_add(at, builder.use("__j"))),
                            library.get(needle, builder.use("__j")),
                        )
                    ),
                    builder.module_builder.set(builder.field(builder.use("__m"), "v"), library.false()),
                ),
            ),
        ]

    pair = builder.tuple(library.ubytes_type(), library.ubytes_type())
    library.define_function(
        top,
        "seq_has",
        pair,
        library.bool_type(),
        builder.sequence(
            builder.let("__found", builder.record(entry("v", library.false()))),
            builder.let("__last", builder.module_builder.operator_sub(library.length(first), library.length(second))),
            library.for_range(
                "__l",
                "__i",
                builder.module_builder.operator_add(builder.use("__last"), builder.int_of(1)),
                *match_at(first, second, builder.use("__i"), "__l2"),
                builder.if_only(
                    builder.field(builder.use("__m"), "v"),
                    builder.module_builder.set(builder.field(builder.use("__found"), "v"), library.true()),
                ),
            ),
            builder.return_(builder.field(builder.use("__found"), "v")),
        ),
    )
    library.define_function(
        top,
        "seq_ends",
        pair,
        library.bool_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__at", builder.module_builder.operator_sub(library.length(first), library.length(second))),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__at"), builder.int_of(0)),
                    builder.module_builder.return_to("m", library.false()),
                ),
                *match_at(first, second, builder.use("__at"), "__l"),
                builder.module_builder.return_to("m", builder.field(builder.use("__m"), "v")),
            ),
        ),
    )
    library.define_function(
        top,
        "seq_starts",
        pair,
        library.bool_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_lt(library.length(first), library.length(second)),
                    builder.module_builder.return_to("m", library.false()),
                ),
                *match_at(first, second, builder.int_of(0), "__l"),
                builder.module_builder.return_to("m", builder.field(builder.use("__m"), "v")),
            ),
        ),
    )


def _scopes(builder, library, top):
    scope_type = library.record_type("scope")
    first, second = library.argument_element(0), library.argument_element(1)
    library.define_function(
        top,
        "next_seq",
        scope_type,
        library.int_type(),
        builder.sequence(
            builder.let("__cell", library.argument("seq")),
            builder.let("__v", library.first(builder.use("__cell"))),
            library.set_at(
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
    id_bytes = library.call("str_bytes", second)
    library.define_function(
        top,
        "take_id",
        builder.tuple(scope_type, library.string_type()),
        None,
        builder.sequence(
            builder.let("__b", id_bytes),
            builder.if_only(
                library.call("seq_has", builder.use("__b"), library.call("str_bytes", builder.string("__"))),
                builder.sequence(
                    builder.let(
                        "__ok",
                        builder.record(
                            entry(
                                "v",
                                library.call(
                                    "seq_starts",
                                    builder.use("__b"),
                                    library.call("str_bytes", builder.string("param__")),
                                ),
                            )
                        ),
                    ),
                    *[
                        builder.if_only(
                            library.call(
                                "seq_ends", builder.use("__b"), library.call("str_bytes", builder.string(suffix))
                            ),
                            builder.module_builder.set(builder.field(builder.use("__ok"), "v"), library.true()),
                        )
                        for suffix in internal
                    ],
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__ok"), "v")),
                        library.panic(
                            builder.string("id "),
                            second,
                            builder.string(" contains a double underscore, which is reserved for generated ids"),
                        ),
                    ),
                ),
            ),
            builder.let("__at", builder.record(entry("s", first), entry("go", library.true()))),
            library.while_(
                "__l",
                builder.field(builder.use("__at"), "go"),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "ids"),
                    "__x",
                    builder.if_only(
                        builder.equal(builder.use("__x"), second),
                        library.panic(
                            builder.string("id "),
                            second,
                            builder.string(" already used in scope "),
                            builder.field(builder.use("__at"), "s", "id"),
                        ),
                    ),
                ),
                builder.module_builder.set(builder.field(builder.use("__at"), "go"), library.false()),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "parent"),
                    "__p",
                    builder.if_only(
                        builder.field(builder.use("__p"), "escapable"),
                        builder.sequence(
                            builder.module_builder.set(
                                builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                            ),
                            builder.module_builder.set(builder.field(builder.use("__at"), "go"), library.true()),
                        ),
                    ),
                ),
            ),
            builder.push(builder.field(first, "ids"), second),
        ),
    )
    # ancestry(scope): the scope, then its parents up to the top
    library.define_function(
        top,
        "ancestry",
        scope_type,
        builder.list_type(scope_type),
        builder.sequence(
            builder.let("__out", library.new_list(library.body_record_type("scope"), builder.use("arg"))),
            builder.let("__at", builder.record(entry("s", builder.use("arg")), entry("go", library.true()))),
            library.while_(
                "__l",
                builder.field(builder.use("__at"), "go"),
                builder.module_builder.set(builder.field(builder.use("__at"), "go"), library.false()),
                builder.foreach(
                    builder.field(builder.use("__at"), "s", "parent"),
                    "__p",
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.field(builder.use("__p"), "scope")),
                        builder.module_builder.set(
                            builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                        ),
                        builder.module_builder.set(builder.field(builder.use("__at"), "go"), library.true()),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # is_anc((a, b)): a is b or one of b's ancestors
    library.define_function(
        top,
        "is_anc",
        builder.tuple(scope_type, scope_type),
        library.bool_type(),
        builder.sequence(
            *library.any_("__r", library.call("ancestry", second), "__s", library.same(builder.use("__s"), first)),
            builder.return_(builder.field(builder.use("__r"), "v")),
        ),
    )
    # common((a, b)): the nearest scope that is an ancestor (or self) of both
    library.define_function(
        top,
        "common",
        builder.tuple(scope_type, scope_type),
        scope_type,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__ob", library.call("ancestry", second)),
                builder.foreach(
                    library.call("ancestry", first),
                    "__s",
                    builder.foreach(
                        builder.use("__ob"),
                        "__o",
                        builder.if_only(
                            library.same(builder.use("__o"), builder.use("__s")),
                            builder.module_builder.return_to("m", builder.use("__s")),
                        ),
                    ),
                ),
                library.panic(
                    builder.string("scopes "),
                    builder.field(first, "id"),
                    builder.string(" and "),
                    builder.field(second, "id"),
                    builder.string(
                        " are in different top level scopes or procedures; values enter procedures through parameters"
                    ),
                ),
            ),
        ),
    )
    # crosses((s, upto)): a boundary that values cannot cross (an array element's) lies between s and its ancestor
    library.define_function(
        top,
        "crosses",
        builder.tuple(scope_type, scope_type),
        library.bool_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__at", builder.record(entry("s", first))),
                library.while_(
                    "__l",
                    builder.not_(library.same(builder.field(builder.use("__at"), "s"), second)),
                    builder.let("__p", library.first(builder.field(builder.use("__at"), "s", "parent"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("__p"), "escapable")),
                        builder.module_builder.return_to("m", library.true()),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                    ),
                ),
                builder.module_builder.return_to("m", library.false()),
            ),
        ),
    )
    library.define_function(
        top,
        "can_share",
        builder.tuple(scope_type, scope_type),
        library.bool_type(),
        builder.sequence(
            builder.let("__c", library.call("common", first, second)),
            builder.return_(
                library.and_(
                    builder.not_(library.call("crosses", first, builder.use("__c"))),
                    builder.not_(library.call("crosses", second, builder.use("__c"))),
                )
            ),
        ),
    )
    # exclusive((a, b)): the scopes are in different variants of one enum (so at most one of them runs)
    child_of = [
        builder.let("__o", library.new_list(library.body_record_type("parent"))),
        builder.let("__at", builder.record(entry("s", builder.use("__start")), entry("go", library.true()))),
        library.while_(
            "__l",
            library.and_(
                builder.field(builder.use("__at"), "go"),
                builder.not_(library.same(builder.field(builder.use("__at"), "s"), builder.use("__c"))),
            ),
            builder.let("__p", library.first(builder.field(builder.use("__at"), "s", "parent"))),
            builder.if_else(
                library.same(builder.field(builder.use("__p"), "scope"), builder.use("__c")),
                builder.sequence(
                    builder.push(builder.use("__o"), builder.use("__p")),
                    builder.module_builder.set(builder.field(builder.use("__at"), "go"), library.false()),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"), builder.field(builder.use("__p"), "scope")
                ),
            ),
        ),
    ]
    library.define_function(
        top,
        "exclusive",
        builder.tuple(scope_type, scope_type),
        library.bool_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__c", library.call("common", first, second)),
                builder.let("__start", first),
                *child_of,
                builder.let("__pa", builder.use("__o")),
                builder.module_builder.set(builder.use("__start"), second),
                *child_of,
                builder.let("__pb", builder.use("__o")),
                builder.if_only(
                    library.empty(builder.use("__pa")), builder.module_builder.return_to("m", library.false())
                ),
                builder.if_only(
                    library.empty(builder.use("__pb")), builder.module_builder.return_to("m", library.false())
                ),
                builder.let("__x", library.first(builder.use("__pa"))),
                builder.let("__y", library.first(builder.use("__pb"))),
                builder.module_builder.return_to(
                    "m",
                    library.and_(
                        library.same(
                            builder.field(builder.use("__x"), "node"), builder.field(builder.use("__y"), "node")
                        ),
                        builder.field(builder.use("__x"), "escapable"),
                    ),
                ),
            ),
        ),
    )
    # new_scope((schema, id, config, seq)): a scope taking its id and its serial id
    library.define_function(
        top,
        "new_scope",
        builder.tuple(
            library.record_type("schema"),
            library.string_type(),
            builder.call(builder.module_builder.types_option(), library.record_type("config")),
            builder.list_type(library.int_type()),
        ),
        scope_type,
        builder.sequence(
            builder.let(
                "__s",
                library.make(
                    "scope",
                    entry("id", library.argument_element(1)),
                    entry("uid", library.fresh_unique()),
                    entry("schema", library.argument_element(0)),
                    entry("seq", library.argument_element(3)),
                    entry("config", library.argument_element(2)),
                    entry("parent", library.new_list(library.body_record_type("parent"))),
                    entry("nodes", library.new_list(library.body_record_type("node"))),
                    entry("serial_nodes", library.new_list(library.body_record_type("node"))),
                    entry("root", library.new_list(library.body_record_type("port"))),
                    entry("ids", library.new_list(library.string_type())),
                    entry("procedure", library.false()),
                    entry("params", library.new_list(library.body_record_type("param"))),
                ),
            ),
            library.call("take_id", builder.use("__s"), library.argument_element(1)),
            library.call(
                "take_id",
                builder.use("__s"),
                builder.concatenate(library.argument_element(1), builder.string("__serial")),
            ),
            builder.return_(builder.use("__s")),
        ),
    )
    # sub_scope({scope, id, node, escapable, isolated, take}): a scope nested in `scope` by the nesting node;
    # `take`: the parent takes the nested scope's id too
    library.define_function(
        top,
        "sub_scope",
        builder.record(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("node", library.record_type("node")),
            entry("escapable", library.bool_type()),
            entry("isolated", library.bool_type()),
            entry("take", library.bool_type()),
        ),
        scope_type,
        builder.sequence(
            builder.let(
                "__s",
                library.call(
                    "new_scope",
                    library.argument("scope", "schema"),
                    library.argument("id"),
                    library.none(library.body_record_type("config")),
                    library.argument("scope", "seq"),
                ),
            ),
            builder.push(
                builder.field(builder.use("__s"), "parent"),
                library.make(
                    "parent",
                    entry("scope", library.argument("scope")),
                    entry("node", library.argument("node")),
                    entry("escapable", library.argument("escapable")),
                    entry("isolated", library.argument("isolated")),
                ),
            ),
            builder.if_only(
                library.argument("take"), library.call("take_id", library.argument("scope"), library.argument("id"))
            ),
            builder.return_(builder.use("__s")),
        ),
    )
    # new_node({scope, id, serial, kind, internal}): a node registered in the scope (user ids hold no `__`;
    # generated ones must)
    library.define_function(
        top,
        "new_node",
        builder.record(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("serial", library.bool_type()),
            entry("kind", library.union_type("kind")),
            entry("internal", library.bool_type()),
        ),
        library.record_type("node"),
        builder.sequence(
            builder.let(
                "__dbl",
                library.call(
                    "seq_has",
                    library.call("str_bytes", library.argument("id")),
                    library.call("str_bytes", builder.string("__")),
                ),
            ),
            builder.if_else(
                library.argument("internal"),
                builder.if_only(
                    builder.not_(builder.use("__dbl")),
                    library.panic(
                        builder.string("internal node id "), library.argument("id"), builder.string(" must hold __")
                    ),
                ),
                builder.if_only(
                    builder.use("__dbl"),
                    library.panic(
                        library.argument("id"),
                        builder.string(" contains a double underscore, which is reserved for generated ids"),
                    ),
                ),
            ),
            library.call("take_id", library.argument("scope"), library.argument("id")),
            builder.let(
                "__n",
                library.make(
                    "node",
                    entry("id", library.argument("id")),
                    entry("uid", library.fresh_unique()),
                    entry("seq", library.call("next_seq", library.argument("scope"))),
                    entry("scope", library.argument("scope")),
                    entry("serial", library.argument("serial")),
                    entry("ports", library.new_list(library.body_record_type("port"))),
                    entry("kind", library.argument("kind")),
                    entry("element", library.new_list(library.body_record_type("scope"))),
                    entry("variants", library.new_list(library.body_record_type("variant"))),
                    entry("default", library.new_list(library.body_record_type("default"))),
                    entry("subs", library.new_list(library.body_record_type("sub"))),
                    entry("fields", library.new_list(library.body_record_type("objfield"))),
                ),
            ),
            builder.if_only(
                library.argument("serial"), builder.push(library.argument("scope", "serial_nodes"), builder.use("__n"))
            ),
            builder.push(library.argument("scope", "nodes"), builder.use("__n")),
            builder.return_(builder.use("__n")),
        ),
    )
    # nested(node): the scopes nested in the node: an enum's variant scopes (the default's last), an element
    library.define_function(
        top,
        "nested",
        library.record_type("node"),
        builder.list_type(scope_type),
        builder.sequence(
            builder.let("__out", library.new_list(library.body_record_type("scope"))),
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


def _ports(builder, library, top):
    node_type = library.record_type("node")
    port_type = library.record_type("port")
    optional_port_type = builder.list_type(library.union_type("ptype"))
    # new_port({node, name, input, cons, type, store, role, derived}): a port in a net of its own (`type`: zero or
    # one ptype; `store`: where the net's value lives)
    library.define_function(
        top,
        "new_port",
        builder.record(
            entry("node", node_type),
            entry("name", library.string_type()),
            entry("input", library.bool_type()),
            entry("cons", library.union_type("cons")),
            entry("type", optional_port_type),
            entry("store", library.union_type("store")),
            entry("role", library.int_type()),
            entry("derived", library.bool_type()),
        ),
        port_type,
        builder.sequence(
            builder.let("__nets", library.new_list(library.body_record_type("net"))),
            builder.let(
                "__p",
                library.make(
                    "port",
                    entry("uid", library.fresh_unique()),
                    entry("seq", library.call("next_seq", library.argument("node", "scope"))),
                    entry("node", library.argument("node")),
                    entry("name", library.argument("name")),
                    entry("input", library.argument("input")),
                    entry("cons", library.argument("cons")),
                    entry("role", library.argument("role")),
                    entry("derived", library.argument("derived")),
                    entry("net", builder.use("__nets")),
                ),
            ),
            builder.push(
                builder.use("__nets"),
                library.make(
                    "net",
                    entry("uid", library.fresh_unique()),
                    entry("ports", library.new_list(library.body_record_type("port"), builder.use("__p"))),
                    entry("type", library.argument("type")),
                    entry("store", library.argument("store")),
                ),
            ),
            builder.push(library.argument("node", "ports"), builder.use("__p")),
            builder.return_(builder.use("__p")),
        ),
    )
    # port_named((node, name)): the node's port of that name
    library.define_function(
        top,
        "port_named",
        builder.tuple(node_type, library.string_type()),
        port_type,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.foreach(
                    builder.field(library.argument_element(0), "ports"),
                    "__p",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("__p"), "name"), library.argument_element(1)),
                        builder.module_builder.return_to("m", builder.use("__p")),
                    ),
                ),
                library.panic(
                    builder.string("node "),
                    builder.field(library.argument_element(0), "id"),
                    builder.string(" has no port "),
                    library.argument_element(1),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "net_of",
        port_type,
        library.record_type("net"),
        builder.sequence(builder.return_(library.first(builder.field(builder.use("arg"), "net")))),
    )
    library.define_function(
        top,
        "port_full_name",
        port_type,
        library.string_type(),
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
    library.define_function(
        top,
        "root_port",
        library.record_type("scope"),
        port_type,
        builder.sequence(
            builder.if_only(
                library.empty(builder.field(builder.use("arg"), "root")),
                library.panic(
                    builder.string("scope "),
                    builder.field(builder.use("arg"), "id"),
                    builder.string(" has no rust root"),
                ),
            ),
            builder.return_(library.first(builder.field(builder.use("arg"), "root"))),
        ),
    )
    # root_type(scope): the type of the scope's root, if it has one and it is known
    library.define_function(
        top,
        "root_type",
        library.record_type("scope"),
        optional_port_type,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    library.empty(builder.field(builder.use("arg"), "root")),
                    library.new_list(library.body_union_type("ptype")),
                    library.call("port_type", library.first(builder.field(builder.use("arg"), "root"))),
                )
            )
        ),
    )
    # ptype_ref(ptype): the data type of a value of the ptype (fixed bytes are bytes, a bit field the unsigned
    # int it is carried as)
    library.define_function(
        top,
        "ptype_width",
        library.int_type(),
        library.int_type(),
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
    library.define_function(
        top,
        "ptype_ref",
        library.union_type("ptype"),
        builder.field(builder.use("tm"), "ref", "type"),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__t",
                    None,
                    entry("bytes", ref_of(builder, library, "bytes")),
                    entry(
                        "bits",
                        ref_of(
                            builder,
                            library,
                            "int",
                            builder.record(
                                entry("signed", library.false()),
                                entry("bits", library.call("ptype_width", builder.field(builder.use("__t"), "n"))),
                            ),
                        ),
                    ),
                    entry("data", builder.field(builder.use("__t"), "ref")),
                )
            )
        ),
    )
    library.define_function(
        top,
        "ptype_text",
        library.union_type("ptype"),
        library.string_type(),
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
    library.define_function(
        top,
        "accepts",
        builder.tuple(library.union_type("cons"), library.union_type("ptype")),
        library.bool_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    library.argument_element(0),
                    "__c",
                    None,
                    entry("any", library.true()),
                    entry(
                        "any_int",
                        builder.match_of(
                            library.argument_element(1),
                            "__t",
                            library.false(),
                            entry(
                                "data",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.field(builder.use("__t"), "ref"), "view"),
                                    "__rv",
                                    library.false(),
                                    entry("int", library.true()),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "bytes_or_bits",
                        builder.match_of(
                            library.argument_element(1),
                            "__t",
                            library.false(),
                            entry("bytes", library.true()),
                            entry("bits", library.true()),
                        ),
                    ),
                    entry(
                        "exact",
                        builder.equal(
                            library.call("ptype_text", builder.field(builder.use("__c"), "t")),
                            library.call("ptype_text", library.argument_element(1)),
                        ),
                    ),
                )
            )
        ),
    )
    # port_type(port): the net's type when a connection fixed it, else what the node derives
    element_root = library.call("root_type", library.first(builder.field(builder.use("__n"), "element")))

    def wrap_ref(constructor):
        return library.block(
            "__b" + constructor,
            builder.let("__rt", library.call("root_type", library.first(builder.field(builder.use("__n"), "element")))),
            builder.if_else(
                library.empty(builder.use("__rt")),
                builder.use("__rt"),
                library.new_list(
                    library.body_union_type("ptype"),
                    port_type_value(
                        builder,
                        library,
                        "data",
                        entry(
                            "ref",
                            ref_of(
                                builder,
                                library,
                                constructor,
                                library.call("ptype_ref", library.first(builder.use("__rt"))),
                            ),
                        ),
                    ),
                ),
            ),
        )

    no_port_type = library.new_list(library.body_union_type("ptype"))
    library.define_function(
        top,
        "port_type",
        port_type,
        optional_port_type,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__net", library.call("net_of", builder.use("arg"))),
                builder.if_only(
                    library.nonempty(builder.field(builder.use("__net"), "type")),
                    builder.module_builder.return_to("m", builder.field(builder.use("__net"), "type")),
                ),
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use("arg"), "name"), builder.string("output"))),
                    builder.module_builder.return_to("m", no_port_type),
                ),
                builder.let("__n", builder.field(builder.use("arg"), "node")),
                builder.module_builder.return_to(
                    "m",
                    match_kind(
                        builder,
                        builder.use("__n"),
                        "__k",
                        no_port_type,
                        entry(
                            "int",
                            library.block(
                                "__bi",
                                builder.let(
                                    "__in",
                                    library.call(
                                        "net_of",
                                        library.call("port_named", builder.use("__n"), builder.string("input")),
                                    ),
                                ),
                                builder.if_else(
                                    library.empty(builder.field(builder.use("__in"), "type")),
                                    no_port_type,
                                    library.block(
                                        "__bi2",
                                        builder.let(
                                            "__bits",
                                            builder.match_of(
                                                library.first(builder.field(builder.use("__in"), "type")),
                                                "__it",
                                                library.panic(
                                                    builder.string("int "),
                                                    builder.field(builder.use("__n"), "id"),
                                                    builder.string(" input must be bytes or bits"),
                                                ),
                                                entry(
                                                    "bytes",
                                                    library.block(
                                                        "__bb",
                                                        builder.if_only(
                                                            builder.module_builder.operator_gt(
                                                                builder.field(builder.use("__it"), "n"),
                                                                builder.int_of(8),
                                                            ),
                                                            library.panic(
                                                                builder.string("int "),
                                                                builder.field(builder.use("__n"), "id"),
                                                                builder.string(" input is more than 8 bytes"),
                                                            ),
                                                        ),
                                                        library.call(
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
                                                    library.call(
                                                        "ptype_width", builder.field(builder.use("__it"), "n")
                                                    ),
                                                ),
                                            ),
                                        ),
                                        library.new_list(
                                            library.body_union_type("ptype"),
                                            port_type_value(
                                                builder,
                                                library,
                                                "data",
                                                entry(
                                                    "ref",
                                                    ref_of(
                                                        builder,
                                                        library,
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
                        entry("sized", element_root),
                        entry("captured", element_root),
                        entry("at", element_root),
                        entry("scan_back", element_root),
                        entry("call", library.call("root_type", builder.field(builder.use("__k"), "procedure"))),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "resolved_type",
        port_type,
        library.union_type("ptype"),
        builder.sequence(
            builder.let("__t", library.call("port_type", builder.use("arg"))),
            builder.if_only(
                library.empty(builder.use("__t")),
                library.panic(
                    builder.string("port "),
                    library.call("port_full_name", builder.use("arg")),
                    builder.string(" has no type; it was never connected"),
                ),
            ),
            builder.return_(library.first(builder.use("__t"))),
        ),
    )
    # inputs_of(node) / contexts_of(node): a custom-like node's input ports (in creation order), split by role
    for name, wants_context in [("inputs_of", False), ("contexts_of", True)]:
        is_context = builder.equal(builder.field(builder.use("__p"), "role"), builder.int_of(ROLE_READER))
        library.define_function(
            top,
            name,
            node_type,
            builder.list_type(port_type),
            builder.sequence(
                builder.let("__out", library.new_list(library.body_record_type("port"))),
                builder.foreach(
                    builder.field(builder.use("arg"), "ports"),
                    "__p",
                    builder.if_only(
                        library.and_(
                            builder.field(builder.use("__p"), "input"),
                            is_context if wants_context else builder.not_(is_context),
                        ),
                        builder.push(builder.use("__out"), builder.use("__p")),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )


def _nets(builder, library, top):
    port_type = library.record_type("port")
    net_type = library.record_type("net")
    # role((port, write)): writer (it produces the net's value in the pass) or reader
    library.define_function(
        top,
        "role",
        builder.tuple(port_type, library.bool_type()),
        library.int_type(),
        builder.sequence(
            builder.let("__p", library.argument_element(0)),
            builder.return_(
                builder.if_else(
                    builder.not_(builder.equal(builder.field(builder.use("__p"), "role"), builder.int_of(ROLE_NONE))),
                    builder.field(builder.use("__p"), "role"),
                    builder.if_else(
                        builder.equal(builder.field(builder.use("__p"), "input"), library.argument_element(1)),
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
                library.length(library.call("ancestry", builder.field(builder.use("__w"), "node", "scope"))),
                builder.int_of(1 << 20),
            ),
            builder.field(builder.use("__w"), "seq"),
        ),
    )
    library.define_function(
        top,
        "writers",
        builder.tuple(net_type, library.bool_type()),
        builder.list_type(port_type),
        builder.sequence(
            # insertion by key
            builder.let("__all", library.new_list(library.body_record_type("port"))),
            builder.let("__keys", library.new_list(library.int_type())),
            builder.foreach(
                builder.field(library.argument_element(0), "ports"),
                "__w",
                builder.if_only(
                    builder.equal(
                        library.call("role", builder.use("__w"), library.argument_element(1)),
                        builder.int_of(ROLE_WRITER),
                    ),
                    builder.sequence(
                        builder.let("__k", key),
                        builder.let("__pos", builder.record(entry("v", library.length(builder.use("__all"))))),
                        library.for_range(
                            "__l",
                            "__i",
                            library.length(builder.use("__all")),
                            builder.if_only(
                                library.and_(
                                    builder.equal(
                                        builder.field(builder.use("__pos"), "v"), library.length(builder.use("__all"))
                                    ),
                                    builder.module_builder.operator_gt(
                                        library.get(builder.use("__keys"), builder.use("__i")), builder.use("__k")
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
                            builder.module_builder.operator_sub(
                                library.length(builder.use("__all")), builder.int_of(1)
                            ),
                        ),
                        library.while_(
                            "__l2",
                            builder.module_builder.operator_gt(
                                builder.use("__j"), builder.field(builder.use("__pos"), "v")
                            ),
                            library.set_at(
                                builder.use("__all"),
                                builder.use("__j"),
                                library.get(
                                    builder.use("__all"),
                                    builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                ),
                            ),
                            library.set_at(
                                builder.use("__keys"),
                                builder.use("__j"),
                                library.get(
                                    builder.use("__keys"),
                                    builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                                ),
                            ),
                            builder.module_builder.set(
                                builder.use("__j"),
                                builder.module_builder.operator_sub(builder.use("__j"), builder.int_of(1)),
                            ),
                        ),
                        library.set_at(
                            builder.use("__all"), builder.field(builder.use("__pos"), "v"), builder.use("__w")
                        ),
                        library.set_at(
                            builder.use("__keys"), builder.field(builder.use("__pos"), "v"), builder.use("__k")
                        ),
                    ),
                ),
            ),
            builder.let("__out", library.new_list(library.body_record_type("port"))),
            builder.foreach(
                builder.use("__all"),
                "__w",
                builder.sequence(
                    *library.any_(
                        "__skip",
                        builder.use("__out"),
                        "__w2",
                        library.call(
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
    library.define_function(
        top,
        "overriding",
        builder.tuple(net_type, library.bool_type(), port_type),
        builder.list_type(port_type),
        builder.sequence(
            builder.let("__win", library.call("writers", library.argument_element(0), library.argument_element(1))),
            builder.let("__out", library.new_list(library.body_record_type("port"))),
            *library.any_(
                "__is", builder.use("__win"), "__w", library.same(builder.use("__w"), library.argument_element(2))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__is"), "v")),
                builder.foreach(
                    builder.use("__win"),
                    "__w",
                    builder.if_only(
                        library.call(
                            "is_anc",
                            builder.field(builder.use("__w"), "node", "scope"),
                            builder.field(library.argument_element(2), "node", "scope"),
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
    library.define_function(
        top,
        "readers",
        builder.tuple(net_type, library.bool_type()),
        builder.list_type(port_type),
        builder.sequence(
            builder.let("__out", library.new_list(library.body_record_type("port"))),
            builder.foreach(
                builder.field(library.argument_element(0), "ports"),
                "__r",
                builder.if_only(
                    builder.equal(
                        library.call("role", builder.use("__r"), library.argument_element(1)),
                        builder.int_of(ROLE_READER),
                    ),
                    builder.push(builder.use("__out"), builder.use("__r")),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # owner(net): the scope holding the net's value: the common ancestor of its ports' scopes
    library.define_function(
        top,
        "owner",
        net_type,
        library.record_type("scope"),
        builder.sequence(
            builder.let(
                "__at",
                builder.record(
                    entry(
                        "s", builder.field(library.first(builder.field(builder.use("arg"), "ports")), "node", "scope")
                    )
                ),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "ports"),
                "__p",
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"),
                    library.call(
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
    library.define_function(
        top,
        "assign_mode",
        builder.tuple(port_type, library.bool_type()),
        library.int_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__net", library.call("net_of", library.argument_element(0))),
                *library.any_(
                    "__w",
                    library.call("writers", builder.use("__net"), library.argument_element(1)),
                    "__x",
                    library.same(builder.use("__x"), library.argument_element(0)),
                ),
                builder.if_only(
                    builder.field(builder.use("__w"), "v"), builder.module_builder.return_to("m", builder.int_of(1))
                ),
                builder.if_only(
                    library.and_(
                        library.and_(
                            library.argument_element(1), builder.field(library.argument_element(0), "derived")
                        ),
                        library.nonempty(
                            library.call(
                                "overriding",
                                builder.use("__net"),
                                library.argument_element(1),
                                library.argument_element(0),
                            )
                        ),
                    ),
                    builder.module_builder.return_to("m", builder.int_of(2)),
                ),
                builder.module_builder.return_to("m", builder.int_of(0)),
            ),
        ),
    )
    library.define_function(
        top,
        "net_describe",
        net_type,
        library.string_type(),
        builder.sequence(
            builder.let("__names", library.new_list(library.string_type())),
            builder.foreach(
                builder.field(builder.use("arg"), "ports"),
                "__p",
                builder.push(builder.use("__names"), library.call("port_full_name", builder.use("__p"))),
            ),
            builder.return_(builder.join(builder.use("__names"), ", ")),
        ),
    )


def _derivable(builder, library, top):
    """`port_derivable(port)`: the port's type follows from its node's other ports (see `port_type`)."""
    library.define_function(
        top,
        "port_derivable",
        library.record_type("port"),
        library.bool_type(),
        builder.sequence(
            builder.return_(
                library.and_(
                    builder.equal(builder.field(builder.use("arg"), "name"), builder.string("output")),
                    is_kind(
                        builder,
                        library,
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


def _connect(builder, library, top):
    """`connect((a, b))`: one output and one input port share a value from then on (their nets merge)."""
    port_type = library.record_type("port")
    first, second = library.argument_element(0), library.argument_element(1)
    out, input_ = builder.use("__out"), builder.use("__inp")

    def full_name(port):
        return library.call("port_full_name", port)

    no_port_type = library.new_list(library.body_union_type("ptype"))

    def check_accepts(port, other_type, other):
        return builder.if_only(
            builder.not_(library.call("accepts", builder.field(port, "cons"), other_type)),
            library.panic(
                builder.string("port "),
                full_name(port),
                builder.string(" accepts "),
                library.call("cons_text", builder.field(port, "cons")),
                builder.string(" but "),
                full_name(other),
                builder.string(" has type "),
                library.call("ptype_text", other_type),
            ),
        )

    library.define_function(
        top,
        "connect",
        builder.tuple(port_type, port_type),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.equal(builder.field(first, "input"), builder.field(second, "input")),
                    library.panic(
                        builder.string("connect requires one output port and one input port, but "),
                        full_name(first),
                        builder.string(" and "),
                        full_name(second),
                        builder.string(" are both "),
                        builder.if_else(
                            builder.field(first, "input"),
                            builder.string_constant("inputs"),
                            builder.string_constant("outputs"),
                        ),
                    ),
                ),
                builder.let("__out", builder.if_else(builder.field(first, "input"), second, first)),
                builder.let("__inp", builder.if_else(builder.field(first, "input"), first, second)),
                builder.let("__so", builder.field(out, "node", "scope")),
                builder.let("__si", builder.field(input_, "node", "scope")),
                builder.if_only(
                    builder.not_(library.call("can_share", builder.use("__so"), builder.use("__si"))),
                    builder.sequence(
                        builder.let("__c", library.call("common", builder.use("__so"), builder.use("__si"))),
                        *[
                            builder.if_only(
                                library.and_(
                                    library.call("crosses", builder.field(port, "node", "scope"), builder.use("__c")),
                                    builder.not_(
                                        builder.equal(builder.field(port, "role"), builder.int_of(ROLE_READER))
                                    ),
                                ),
                                library.panic(
                                    builder.string("ports "),
                                    full_name(out),
                                    builder.string(" and "),
                                    full_name(input_),
                                    builder.string(
                                        " are in scopes that can't share values (array elements can't exchange values"
                                        " with the outside, except through context ports which only read the value)"
                                    ),
                                ),
                            )
                            for port in [out, input_]
                        ],
                    ),
                ),
                # a port whose type follows from the node's other ports (an int's output from its input, a nesting
                # node's from its element's root, a call's from the procedure's) is typed by them, never by what it
                # is connected to
                *[
                    builder.if_only(
                        library.and_(
                            library.call("port_derivable", port), library.empty(library.call("port_type", port))
                        ),
                        library.panic(
                            builder.string("port "),
                            full_name(port),
                            builder.string(" has no type yet; connect the inputs of a node before its outputs"),
                        ),
                    )
                    for port in [out, input_]
                ],
                builder.let("__to", library.call("port_type", out)),
                builder.let("__ti", library.call("port_type", input_)),
                builder.let("__t", builder.record(entry("v", no_port_type))),
                builder.if_else(
                    library.nonempty(builder.use("__to")),
                    builder.if_else(
                        library.nonempty(builder.use("__ti")),
                        builder.sequence(
                            builder.let("__x", library.first(builder.use("__to"))),
                            builder.let("__y", library.first(builder.use("__ti"))),
                            builder.module_builder.set(
                                builder.field(builder.use("__t"), "v"),
                                library.call("ptype_meet", builder.use("__x"), builder.use("__y")),
                            ),
                            builder.if_only(
                                library.empty(builder.field(builder.use("__t"), "v")),
                                library.panic(
                                    builder.string("type mismatch: "),
                                    full_name(out),
                                    builder.string(" is "),
                                    library.call("ptype_text", builder.use("__x")),
                                    builder.string(" but "),
                                    full_name(input_),
                                    builder.string(" is "),
                                    library.call("ptype_text", builder.use("__y")),
                                ),
                            ),
                        ),
                        builder.sequence(
                            check_accepts(input_, library.first(builder.use("__to")), out),
                            builder.module_builder.set(builder.field(builder.use("__t"), "v"), builder.use("__to")),
                        ),
                    ),
                    builder.if_else(
                        library.nonempty(builder.use("__ti")),
                        builder.sequence(
                            check_accepts(out, library.first(builder.use("__ti")), input_),
                            builder.module_builder.set(builder.field(builder.use("__t"), "v"), builder.use("__ti")),
                        ),
                        library.panic(
                            builder.string("neither "),
                            full_name(out),
                            builder.string(" nor "),
                            full_name(input_),
                            builder.string(" has a known type yet; connect the inputs of a node before its outputs"),
                        ),
                    ),
                ),
                builder.let("__na", library.call("net_of", out)),
                builder.let("__nb", library.call("net_of", input_)),
                builder.if_only(
                    library.same(builder.use("__na"), builder.use("__nb")), builder.module_builder.return_label("m")
                ),
                # the merged net's ports in creation order
                builder.let("__ports", library.new_list(library.body_record_type("port"))),
                builder.let("__ia", builder.record(entry("v", builder.int_of(0)))),
                builder.let("__ib", builder.record(entry("v", builder.int_of(0)))),
                builder.let("__pa", builder.field(builder.use("__na"), "ports")),
                builder.let("__pb", builder.field(builder.use("__nb"), "ports")),
                library.while_(
                    "__l",
                    library.or_(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("__ia"), "v"), library.length(builder.use("__pa"))
                        ),
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("__ib"), "v"), library.length(builder.use("__pb"))
                        ),
                    ),
                    builder.if_else(
                        library.or_(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("__ib"), "v"), library.length(builder.use("__pb"))
                            ),
                            library.and_(
                                builder.module_builder.operator_lt(
                                    builder.field(builder.use("__ia"), "v"), library.length(builder.use("__pa"))
                                ),
                                builder.module_builder.operator_lt(
                                    builder.field(
                                        library.get(builder.use("__pa"), builder.field(builder.use("__ia"), "v")), "seq"
                                    ),
                                    builder.field(
                                        library.get(builder.use("__pb"), builder.field(builder.use("__ib"), "v")), "seq"
                                    ),
                                ),
                            ),
                        ),
                        builder.sequence(
                            builder.push(
                                builder.use("__ports"),
                                library.get(builder.use("__pa"), builder.field(builder.use("__ia"), "v")),
                            ),
                            builder.increment(builder.field(builder.use("__ia"), "v")),
                        ),
                        builder.sequence(
                            builder.push(
                                builder.use("__ports"),
                                library.get(builder.use("__pb"), builder.field(builder.use("__ib"), "v")),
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
                            library.panic(
                                builder.string("can't connect "),
                                full_name(out),
                                builder.string(" and "),
                                full_name(input_),
                                builder.string(": both are serial ranges; use an intermediate node"),
                            ),
                            entry("var", builder.field(builder.use("__na"), "store")),
                        ),
                        entry("var", builder.field(builder.use("__nb"), "store")),
                    ),
                ),
                builder.let(
                    "__net",
                    library.make(
                        "net",
                        entry("uid", library.fresh_unique()),
                        entry("ports", builder.use("__ports")),
                        entry("type", builder.field(builder.use("__t"), "v")),
                        entry("store", builder.use("__store")),
                    ),
                ),
                builder.foreach(
                    builder.use("__ports"),
                    "__p",
                    library.set_at(builder.field(builder.use("__p"), "net"), builder.int_of(0), builder.use("__net")),
                ),
            ),
        ),
    )
    # ptype_meet((a, b)): the type of a net joining values of the two types, none when they cannot meet: equal
    # types, or a serial range's bytes or bits with the data type it is read as (a fixed run of bytes is a
    # `bytes` value, a bit field the unsigned int carrying it): the net keeps the serial type
    library.define_function(
        top,
        "ptype_meet",
        builder.tuple(library.union_type("ptype"), library.union_type("ptype")),
        builder.list_type(library.union_type("ptype")),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.if_only(
                    builder.equal(library.call("ptype_text", first), library.call("ptype_text", second)),
                    builder.module_builder.return_to("m", library.new_list(library.body_union_type("ptype"), first)),
                ),
                *[
                    builder.match_of(
                        serial_type,
                        "__s",
                        builder.sequence(),
                        *[
                            entry(
                                tag,
                                builder.match_of(
                                    data_type,
                                    "__d",
                                    builder.sequence(),
                                    entry(
                                        "data",
                                        builder.if_only(
                                            builder.equal(
                                                builder.call(
                                                    builder.lower(builder.field(builder.use("tm"), "ref_text")),
                                                    library.call("ptype_ref", serial_type),
                                                ),
                                                library.call("ptype_text", data_type),
                                            ),
                                            builder.module_builder.return_to(
                                                "m", library.new_list(library.body_union_type("ptype"), serial_type)
                                            ),
                                        ),
                                    ),
                                ),
                            )
                            for tag in ["bytes", "bits"]
                        ],
                    )
                    for serial_type, data_type in [(first, second), (second, first)]
                ],
                builder.module_builder.return_to("m", library.new_list(library.body_union_type("ptype"))),
            ),
        ),
    )
    library.define_function(
        top,
        "cons_text",
        library.union_type("cons"),
        library.string_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__c",
                    None,
                    entry("any", builder.string_constant("any type")),
                    entry("any_int", builder.string_constant("any integer")),
                    entry("bytes_or_bits", builder.string_constant("a fixed byte array or bit field")),
                    entry("exact", library.call("ptype_text", builder.field(builder.use("__c"), "t"))),
                )
            )
        ),
    )


FUNCTIONS += ["ptype_meet", "cons_text", "port_derivable"]
