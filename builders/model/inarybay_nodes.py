"""inarybay.atz, part two: the schema-building functions (the crate's `Schema`, `Scope`, `Serial`, `Range` and node
constructors). See inarybay.py for the module's description."""

from ..eco_mb import entry
from .inarybay_graph import ROLE_NONE, ROLE_READER, ROLE_WRITER, cons, kind, ptype, ref_of, store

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
    "tag_str",
    "tag_bytes",
]

FUNCTIONS = EXPORTED[:] + ["sub_port", "add_element", "make_range", "element_scope", "check_variant"]
FUNCTIONS.remove("connect")


def _n(builder, library, scope, id_, serial, kind_expr, internal=False):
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


def _port(builder, library, node, name, input_, cons_expr, type_=None, store_expr=None, role=ROLE_NONE, derived=False):
    return library.call(
        "new_port",
        builder.record(
            entry("node", node),
            entry("name", builder.string(name) if isinstance(name, str) else name),
            entry("input", library.true() if input_ else library.false()),
            entry("cons", cons_expr),
            entry(
                "type",
                (
                    library.new_list(library.body_union_type("ptype"))
                    if type_ is None
                    else library.new_list(library.body_union_type("ptype"), type_)
                ),
            ),
            entry("store", store(builder, library, "var") if store_expr is None else store_expr),
            entry("role", builder.int_of(role)),
            entry("derived", library.true() if derived else library.false()),
        ),
    )


def _any(builder, library):
    return cons(builder, library, "any")


def _data(builder, library, ref):
    return ptype(builder, library, "data", entry("ref", ref))


def functions(builder, library, top):
    scope_t = library.record_type("scope")
    node_t = library.record_type("node")
    port_t = library.record_type("port")
    ref_t = builder.field(builder.use("tm"), "ref", "type")
    handle_t = builder.field(builder.use("tm"), "handle", "type")
    arg = library.argument

    def rec_t(*fields):
        return builder.record(*fields)

    sid = rec_t(entry("scope", scope_t), entry("id", library.string_type()))

    def ret(*fields):
        return builder.return_(builder.record(*fields))

    # --- schema, scopes, procedures ---
    library.func(
        top,
        "schema",
        builder.tuple(),
        library.record_type("schema"),
        builder.sequence(
            builder.return_(
                library.make(
                    "schema",
                    entry("uid", library.fresh_unique()),
                    entry("seq", library.new_list(library.int_type(), builder.int_of(0))),
                    entry("tops", library.new_list(library.body_record_type("scope"))),
                    entry("procs", library.new_list(library.body_record_type("scope"))),
                )
            )
        ),
    )
    library.func(
        top,
        "scope",
        rec_t(
            entry("schema", library.record_type("schema")),
            entry("id", library.string_type()),
            entry("prefix", library.string_type()),
            entry("read", library.bool_type()),
            entry("write", library.bool_type()),
        ),
        scope_t,
        builder.sequence(
            builder.foreach(
                arg("schema", "tops"),
                "__o",
                builder.match_of(
                    builder.field(builder.use("__o"), "config"),
                    "__c",
                    None,
                    entry(
                        "some",
                        builder.if_only(
                            builder.equal(builder.field(builder.use("__c"), "prefix"), arg("prefix")),
                            library.panic(
                                builder.string("the prefix for top level scope "),
                                arg("id"),
                                builder.string(" is not unique"),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.let(
                "__s",
                library.call(
                    "new_scope",
                    arg("schema"),
                    arg("id"),
                    library.some(
                        library.body_record_type("config"),
                        library.make(
                            "config",
                            entry("prefix", arg("prefix")),
                            entry("read", arg("read")),
                            entry("write", arg("write")),
                        ),
                    ),
                    arg("schema", "seq"),
                ),
            ),
            builder.push(arg("schema", "tops"), builder.use("__s")),
            builder.return_(builder.use("__s")),
        ),
    )
    library.func(
        top,
        "procedure",
        rec_t(entry("schema", library.record_type("schema")), entry("id", library.string_type())),
        scope_t,
        builder.sequence(
            builder.foreach(
                arg("schema", "procs"),
                "__o",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__o"), "id"), arg("id")),
                    library.panic(builder.string("procedure id "), arg("id"), builder.string(" is not unique")),
                ),
            ),
            builder.let(
                "__s",
                library.call(
                    "new_scope",
                    arg("schema"),
                    arg("id"),
                    library.none(library.body_record_type("config")),
                    arg("schema", "seq"),
                ),
            ),
            builder.module_builder.set(builder.field(builder.use("__s"), "procedure"), library.true()),
            builder.push(arg("schema", "procs"), builder.use("__s")),
            builder.return_(builder.use("__s")),
        ),
    )
    library.func(
        top,
        "param",
        rec_t(entry("scope", scope_t), entry("name", library.string_type()), entry("type", ref_t)),
        port_t,
        builder.sequence(
            builder.if_only(
                builder.not_(arg("scope", "procedure")),
                library.panic(
                    builder.string("parameters can only be declared on procedures, but "),
                    arg("scope", "id"),
                    builder.string(" isn't one"),
                ),
            ),
            builder.foreach(
                arg("scope", "params"),
                "__x",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__x"), "name"), arg("name")),
                    library.panic(
                        builder.string("procedure "),
                        arg("scope", "id"),
                        builder.string(" already has a parameter named "),
                        arg("name"),
                    ),
                ),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    builder.concatenate(builder.string("param__"), arg("name")),
                    False,
                    kind(builder, library, "param", entry("name", arg("name"))),
                    True,
                ),
            ),
            builder.let(
                "__p",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, library),
                    _data(builder, library, arg("type")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            builder.push(
                arg("scope", "params"),
                library.make("param", entry("name", arg("name")), entry("port", builder.use("__p"))),
            ),
            builder.return_(builder.use("__p")),
        ),
    )

    # --- fixed ranges ---
    range_t = library.record_type("range")
    library.func(
        top,
        "make_range",
        rec_t(entry("node", node_t), entry("cursor", library.int_type()), entry("msb", library.bool_type())),
        range_t,
        builder.sequence(
            builder.return_(
                library.make(
                    "range",
                    entry("node", arg("node")),
                    entry("cursor", library.new_list(library.int_type(), arg("cursor"))),
                    entry("msb", arg("msb")),
                )
            )
        ),
    )
    library.func(
        top,
        "fixed_range",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("bytes", library.int_type())),
        range_t,
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "fixed_range", entry("len", arg("bytes"))),
                ),
            ),
            builder.return_(
                library.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.use("__n")),
                        entry("cursor", builder.int_of(0)),
                        entry("msb", library.false()),
                    ),
                )
            ),
        ),
    )
    # sub_port({range, start, bytes, bits}): a port onto the range's bits from `start` (bits from the range's
    # start), `bytes` bytes and `bits` bits long: a fixed byte array when byte-aligned whole bytes, else a bit field
    seg_len = builder.field(builder.use("__fr"), "len")
    library.func(
        top,
        "sub_port",
        rec_t(
            entry("range", range_t),
            entry("start", library.int_type()),
            entry("bytes", library.int_type()),
            entry("bits", library.int_type()),
        ),
        port_t,
        builder.sequence(
            builder.let("__node", arg("range", "node")),
            builder.let(
                "__fr",
                builder.match_of(
                    builder.field(builder.use("__node"), "kind"),
                    "__k",
                    library.panic(builder.string("not a fixed range")),
                    entry("fixed_range", builder.use("__k")),
                ),
            ),
            builder.let(
                "__len",
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(arg("bytes"), builder.int_of(8)), arg("bits")
                ),
            ),
            builder.let("__sb", builder.module_builder.operator_div(arg("start"), builder.int_of(8))),
            builder.let("__si", builder.module_builder.operator_mod(arg("start"), builder.int_of(8))),
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.module_builder.operator_add(arg("start"), builder.use("__len")),
                    builder.module_builder.operator_mul(seg_len, builder.int_of(8)),
                ),
                library.panic(
                    builder.string("range "),
                    builder.field(builder.use("__node"), "id"),
                    builder.string(" is "),
                    builder.to_string(seg_len),
                    builder.string(" bytes but a sub-range extends to bit "),
                    builder.to_string(builder.module_builder.operator_add(arg("start"), builder.use("__len"))),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__len"), builder.int_of(0)),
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
                    builder.to_string(builder.use("__sb")),
                    builder.string("_"),
                    builder.to_string(builder.use("__si")),
                    builder.string("_l"),
                    builder.to_string(arg("bytes")),
                    builder.string("_"),
                    builder.to_string(arg("bits")),
                ),
            ),
            builder.let(
                "__p",
                builder.if_else(
                    library.and_(
                        builder.equal(arg("bits"), builder.int_of(0)),
                        builder.equal(builder.use("__si"), builder.int_of(0)),
                    ),
                    library.block(
                        "__b1",
                        builder.let("__t", ptype(builder, library, "bytes", entry("n", arg("bytes")))),
                        _port(
                            builder,
                            library,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            cons(builder, library, "exact", entry("t", builder.use("__t"))),
                            builder.use("__t"),
                            store(
                                builder,
                                library,
                                "slice",
                                entry("seg", builder.use("__node")),
                                entry("seg_len", seg_len),
                                entry("start", builder.use("__sb")),
                                entry("len", arg("bytes")),
                            ),
                        ),
                    ),
                    library.block(
                        "__b2",
                        builder.if_only(
                            builder.module_builder.operator_gt(builder.use("__len"), builder.int_of(64)),
                            library.panic(
                                builder.string("bit field of "),
                                builder.field(builder.use("__node"), "id"),
                                builder.string(" is "),
                                builder.to_string(builder.use("__len")),
                                builder.string(" bits but at most 64 are supported"),
                            ),
                        ),
                        builder.let("__t", ptype(builder, library, "bits", entry("n", builder.use("__len")))),
                        _port(
                            builder,
                            library,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            cons(builder, library, "exact", entry("t", builder.use("__t"))),
                            builder.use("__t"),
                            store(
                                builder,
                                library,
                                "bits",
                                entry("seg", builder.use("__node")),
                                entry("start_bit", arg("start")),
                                entry("bits", builder.use("__len")),
                                entry("msb", arg("range", "msb")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.push(
                builder.field(builder.use("__node"), "subs"),
                library.make(
                    "sub",
                    entry("start", arg("start")),
                    entry("len", builder.use("__len")),
                    entry("port", builder.use("__p")),
                ),
            ),
            builder.return_(builder.use("__p")),
        ),
    )
    library.func(
        top,
        "range_port",
        range_t,
        port_t,
        builder.sequence(
            builder.let(
                "__len",
                builder.match_of(
                    builder.field(builder.use("arg"), "node", "kind"),
                    "__k",
                    library.panic(builder.string("not a fixed range")),
                    entry("fixed_range", builder.field(builder.use("__k"), "len")),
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
                                    entry("msb", library.false()),
                                ),
                            ),
                        ),
                        entry("start", builder.int_of(0)),
                        entry("bytes", builder.use("__len")),
                        entry("bits", builder.int_of(0)),
                    ),
                )
            ),
        ),
    )
    library.func(
        top,
        "range_msb_first",
        range_t,
        range_t,
        builder.sequence(
            builder.return_(
                library.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.field(builder.use("arg"), "node")),
                        entry("cursor", library.first(builder.field(builder.use("arg"), "cursor"))),
                        entry("msb", library.true()),
                    ),
                )
            )
        ),
    )
    library.func(
        top,
        "range_sub",
        rec_t(entry("range", range_t), entry("bytes", library.int_type()), entry("bits", library.int_type())),
        port_t,
        builder.sequence(
            builder.let("__start", library.first(arg("range", "cursor"))),
            builder.let(
                "__p",
                library.call(
                    "sub_port",
                    builder.record(
                        entry("range", arg("range")),
                        entry("start", builder.use("__start")),
                        entry("bytes", arg("bytes")),
                        entry("bits", arg("bits")),
                    ),
                ),
            ),
            library.set_at(
                arg("range", "cursor"),
                builder.int_of(0),
                builder.module_builder.operator_add(
                    builder.use("__start"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(arg("bytes"), builder.int_of(8)), arg("bits")
                    ),
                ),
            ),
            builder.return_(builder.use("__p")),
        ),
    )
    library.func(
        top,
        "range_sub_at",
        rec_t(
            entry("range", range_t),
            entry("start_bytes", library.int_type()),
            entry("start_bits", library.int_type()),
            entry("bytes", library.int_type()),
            entry("bits", library.int_type()),
        ),
        port_t,
        builder.sequence(
            builder.return_(
                library.call(
                    "sub_port",
                    builder.record(
                        entry("range", arg("range")),
                        entry(
                            "start",
                            builder.module_builder.operator_add(
                                builder.module_builder.operator_mul(arg("start_bytes"), builder.int_of(8)),
                                arg("start_bits"),
                            ),
                        ),
                        entry("bytes", arg("bytes")),
                        entry("bits", arg("bits")),
                    ),
                )
            )
        ),
    )

    # --- other serial nodes ---
    library.func(
        top,
        "align",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("shift", library.int_type()),
            entry("alignment", library.int_type()),
        ),
        None,
        builder.sequence(
            builder.if_only(
                builder.module_builder.operator_lt(arg("alignment"), builder.int_of(1)),
                library.panic(builder.string("alignment must be at least 1")),
            ),
            _n(
                builder,
                library,
                arg("scope"),
                arg("id"),
                True,
                kind(builder, library, "align", entry("shift", arg("shift")), entry("alignment", arg("alignment"))),
            ),
        ),
    )

    def bytes_out(node):
        return _port(
            builder,
            library,
            node,
            "output",
            False,
            _any(builder, library),
            _data(builder, library, ref_of(builder, library, "bytes")),
        )

    library.func(
        top,
        "dynamic_bytes",
        sid,
        rec_t(entry("len", port_t), entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n", _n(builder, library, arg("scope"), arg("id"), True, kind(builder, library, "dynamic_bytes"))
            ),
            builder.let(
                "__len",
                _port(
                    builder, library, builder.use("__n"), "len", True, cons(builder, library, "any_int"), derived=True
                ),
            ),
            ret(entry("len", builder.use("__len")), entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    library.func(
        top,
        "delimited_bytes",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("delimiter", library.ubytes_type())),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.if_only(
                library.empty(arg("delimiter")),
                library.panic(builder.string("delimiter for "), arg("id"), builder.string(" must not be empty")),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "delimited_bytes", entry("delimiter", arg("delimiter"))),
                ),
            ),
            ret(entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    library.func(
        top,
        "remaining_bytes",
        sid,
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n", _n(builder, library, arg("scope"), arg("id"), True, kind(builder, library, "remaining_bytes"))
            ),
            ret(entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    library.func(
        top,
        "varint",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("zigzag", library.bool_type())),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "varint", entry("zigzag", arg("zigzag"))),
                ),
            ),
            ret(
                entry(
                    "output",
                    _port(
                        builder,
                        library,
                        builder.use("__n"),
                        "output",
                        False,
                        _any(builder, library),
                        _data(
                            builder,
                            library,
                            ref_of(
                                builder,
                                library,
                                "int",
                                builder.record(entry("signed", arg("zigzag")), entry("bits", builder.int_of(64))),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # element_scope((scope, id)): a nesting node's element scope, before the node (`add_element` attaches it)
    library.func(
        top,
        "element_scope",
        builder.tuple(scope_t, library.string_type()),
        scope_t,
        builder.sequence(
            builder.return_(
                library.call(
                    "new_scope",
                    builder.field(library.argument_element(0), "schema"),
                    builder.concatenate(library.argument_element(1), builder.string("__scope")),
                    library.none(library.body_record_type("config")),
                    builder.field(library.argument_element(0), "seq"),
                )
            )
        ),
    )
    # add_element({node, element, escapable, isolated, take}): the element scope nested in the node's scope
    library.func(
        top,
        "add_element",
        rec_t(
            entry("node", node_t),
            entry("element", scope_t),
            entry("escapable", library.bool_type()),
            entry("isolated", library.bool_type()),
            entry("take", library.bool_type()),
        ),
        None,
        builder.sequence(
            builder.push(
                arg("element", "parent"),
                library.make(
                    "parent",
                    entry("scope", arg("node", "scope")),
                    entry("node", arg("node")),
                    entry("escapable", arg("escapable")),
                    entry("isolated", arg("isolated")),
                ),
            ),
            builder.push(arg("node", "element"), arg("element")),
            builder.if_only(arg("take"), library.call("take_id", arg("node", "scope"), arg("element", "id"))),
        ),
    )

    def attach(escapable, isolated, take):
        return library.call(
            "add_element",
            builder.record(
                entry("node", builder.use("__n")),
                entry("element", builder.use("__el")),
                entry("escapable", library.true() if escapable else library.false()),
                entry("isolated", library.true() if isolated else library.false()),
                entry("take", library.true() if take else library.false()),
            ),
        )

    output_port = lambda: _port(
        builder, library, builder.use("__n"), "output", False, _any(builder, library)
    )  # noqa: E731
    for name, mode, extra_arg in [
        ("dynamic_array", 0, None),
        ("fixed_array", 1, ("count", library.int_type())),
        ("remaining_array", 2, None),
        ("array_until", 3, None),
    ]:
        arg_fields = [entry("scope", scope_t), entry("id", library.string_type())] + (
            [entry(*extra_arg)] if extra_arg else []
        )
        ret_fields = [entry("node", node_t)]
        if mode == 0:
            ret_fields.append(entry("len", port_t))
        ret_fields += [entry("output", port_t), entry("element", scope_t)]
        if mode == 3:
            ret_fields.append(entry("stop", port_t))
        stmts = [builder.let("__el", library.call("element_scope", arg("scope"), arg("id")))]
        if mode == 3:
            stmts += [
                builder.let(
                    "__sn",
                    _n(
                        builder,
                        library,
                        builder.use("__el"),
                        builder.concatenate(arg("id"), builder.string("__stop")),
                        False,
                        kind(builder, library, "stop"),
                        True,
                    ),
                ),
                builder.let(
                    "__stop",
                    _port(
                        builder,
                        library,
                        builder.use("__sn"),
                        "stop",
                        True,
                        cons(
                            builder,
                            library,
                            "exact",
                            entry("t", _data(builder, library, ref_of(builder, library, "bool"))),
                        ),
                        role=ROLE_READER,
                    ),
                ),
            ]
        count = arg("count") if mode == 1 else builder.int_of(0)
        stmts += [
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "array", entry("mode", builder.int_of(mode)), entry("count", count)),
                ),
            ),
            attach(False, False, False),
        ]
        rets = [entry("node", builder.use("__n"))]
        if mode == 0:
            stmts.append(
                builder.let(
                    "__len",
                    _port(
                        builder,
                        library,
                        builder.use("__n"),
                        "len",
                        True,
                        cons(builder, library, "any_int"),
                        derived=True,
                    ),
                )
            )
            rets.append(entry("len", builder.use("__len")))
        stmts.append(builder.let("__out", output_port()))
        rets += [entry("output", builder.use("__out")), entry("element", builder.use("__el"))]
        if mode == 3:
            rets.append(entry("stop", builder.use("__stop")))
        library.func(top, name, rec_t(*arg_fields), rec_t(*ret_fields), builder.sequence(*stmts, ret(*rets)))
    library.func(
        top,
        "captured",
        sid,
        rec_t(entry("bytes", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", library.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, library, arg("scope"), arg("id"), True, kind(builder, library, "captured"))),
            attach(True, False, True),
            builder.let(
                "__b",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "bytes",
                    False,
                    _any(builder, library),
                    _data(builder, library, ref_of(builder, library, "bytes")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            builder.let("__out", output_port()),
            ret(
                entry("bytes", builder.use("__b")),
                entry("output", builder.use("__out")),
                entry("element", builder.use("__el")),
            ),
        ),
    )
    for name, end in [("at", False), ("at_end", True)]:
        library.func(
            top,
            name,
            sid,
            rec_t(entry("pos", port_t), entry("output", port_t), entry("element", scope_t)),
            builder.sequence(
                builder.let("__el", library.call("element_scope", arg("scope"), arg("id"))),
                builder.let(
                    "__n",
                    _n(
                        builder,
                        library,
                        arg("scope"),
                        arg("id"),
                        True,
                        kind(builder, library, "at", entry("end", library.true() if end else library.false())),
                    ),
                ),
                attach(True, False, True),
                builder.let(
                    "__pos",
                    _port(
                        builder,
                        library,
                        builder.use("__n"),
                        "pos",
                        True,
                        cons(builder, library, "any_int"),
                        role=ROLE_READER,
                    ),
                ),
                builder.let("__out", output_port()),
                ret(
                    entry("pos", builder.use("__pos")),
                    entry("output", builder.use("__out")),
                    entry("element", builder.use("__el")),
                ),
            ),
        )
    library.func(
        top,
        "scan_back",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("signature", library.ubytes_type()),
            entry("max_distance", library.long_type()),
        ),
        rec_t(entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.if_only(
                library.empty(arg("signature")),
                library.panic(builder.string("scan_back "), arg("id"), builder.string(" has an empty signature")),
            ),
            builder.let("__el", library.call("element_scope", arg("scope"), arg("id"))),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(
                        builder,
                        library,
                        "scan_back",
                        entry("signature", arg("signature")),
                        entry("max_distance", arg("max_distance")),
                    ),
                ),
            ),
            attach(True, True, True),
            builder.let("__out", output_port()),
            ret(entry("output", builder.use("__out")), entry("element", builder.use("__el"))),
        ),
    )
    library.func(
        top,
        "option",
        sid,
        rec_t(entry("present", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", library.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, library, arg("scope"), arg("id"), True, kind(builder, library, "option"))),
            attach(True, False, True),
            builder.let(
                "__pr",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "present",
                    True,
                    cons(
                        builder, library, "exact", entry("t", _data(builder, library, ref_of(builder, library, "bool")))
                    ),
                    derived=True,
                ),
            ),
            builder.let("__out", output_port()),
            ret(
                entry("present", builder.use("__pr")),
                entry("output", builder.use("__out")),
                entry("element", builder.use("__el")),
            ),
        ),
    )
    library.func(
        top,
        "sized",
        sid,
        rec_t(entry("len", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", library.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, library, arg("scope"), arg("id"), True, kind(builder, library, "sized"))),
            attach(True, True, True),
            builder.let(
                "__len",
                _port(
                    builder, library, builder.use("__n"), "len", True, cons(builder, library, "any_int"), derived=True
                ),
            ),
            builder.let("__out", output_port()),
            ret(
                entry("len", builder.use("__len")),
                entry("output", builder.use("__out")),
                entry("element", builder.use("__el")),
            ),
        ),
    )

    # --- enums ---
    library.func(
        top,
        "enum_",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("type", handle_t)),
        rec_t(entry("node", node_t), entry("tag", port_t), entry("output", port_t)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(arg("type"), "kind"),
                "__hk",
                library.panic(
                    builder.string("enum "),
                    arg("id"),
                    builder.string(": the type "),
                    builder.call_method_no_argument(arg("type"), "name"),
                    builder.string(" is not a union"),
                ),
                entry("union", builder.sequence()),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "enum_", entry("type", arg("type"))),
                ),
            ),
            builder.let(
                "__tag", _port(builder, library, builder.use("__n"), "tag", True, _any(builder, library), derived=True)
            ),
            builder.let(
                "__out",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, library),
                    _data(builder, library, ref_of(builder, library, "named", arg("type"))),
                ),
            ),
            ret(
                entry("node", builder.use("__n")),
                entry("tag", builder.use("__tag")),
                entry("output", builder.use("__out")),
            ),
        ),
    )
    enum_type = builder.match_of(
        library.argument("enum_", "kind"),
        "__ek",
        library.panic(builder.string("not an enum node")),
        entry("enum_", builder.field(builder.use("__ek"), "type")),
    )
    # check_variant((enum node, variant handle)): the variant is the enum type's and not taken yet
    library.func(
        top,
        "check_variant",
        builder.tuple(node_t, builder.field(builder.use("tm"), "variant", "type")),
        None,
        builder.sequence(
            builder.let(
                "__h",
                builder.match_of(
                    builder.field(library.argument_element(0), "kind"),
                    "__ek",
                    library.panic(builder.string("not an enum node")),
                    entry("enum_", builder.field(builder.use("__ek"), "type")),
                ),
            ),
            *library.any_(
                "__of",
                builder.call_method_no_argument(builder.use("__h"), "variants"),
                "__v",
                builder.equal(
                    builder.call_method_no_argument(builder.use("__v"), "id"),
                    builder.call_method_no_argument(library.argument_element(1), "id"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__of"), "v")),
                library.panic(
                    builder.string("the variant "),
                    builder.call_method_no_argument(library.argument_element(1), "name"),
                    builder.string(" is not of the union "),
                    builder.call_method_no_argument(builder.use("__h"), "name"),
                ),
            ),
            *library.any_(
                "__dup",
                builder.field(library.argument_element(0), "variants"),
                "__v",
                builder.equal(
                    builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "id"),
                    builder.call_method_no_argument(library.argument_element(1), "id"),
                ),
            ),
            builder.foreach(
                builder.field(library.argument_element(0), "default"),
                "__d",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.field(builder.use("__d"), "variant"), "id"),
                        builder.call_method_no_argument(library.argument_element(1), "id"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("__dup"), "v"), library.true()),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__dup"), "v"),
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
    variant_t = builder.field(builder.use("tm"), "variant", "type")
    library.func(
        top,
        "variant",
        rec_t(
            entry("enum_", node_t),
            entry("id", library.string_type()),
            entry("variant", variant_t),
            entry("tag", library.union_type("constv")),
        ),
        scope_t,
        builder.sequence(
            library.call("check_variant", arg("enum_"), arg("variant")),
            builder.let(
                "__s",
                library.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", arg("enum_", "scope")),
                        entry("id", arg("id")),
                        entry("node", arg("enum_")),
                        entry("escapable", library.true()),
                        entry("isolated", library.false()),
                        entry("take", library.true()),
                    ),
                ),
            ),
            builder.push(
                arg("enum_", "variants"),
                library.make(
                    "variant",
                    entry("variant", arg("variant")),
                    entry("tag", arg("tag")),
                    entry("element", library.new_list(library.body_record_type("scope"), builder.use("__s"))),
                ),
            ),
            builder.return_(builder.use("__s")),
        ),
    )
    library.func(
        top,
        "variant_unit",
        rec_t(entry("enum_", node_t), entry("variant", variant_t), entry("tag", library.union_type("constv"))),
        None,
        builder.sequence(
            library.call("check_variant", arg("enum_"), arg("variant")),
            builder.push(
                arg("enum_", "variants"),
                library.make(
                    "variant",
                    entry("variant", arg("variant")),
                    entry("tag", arg("tag")),
                    entry("element", library.new_list(library.body_record_type("scope"))),
                ),
            ),
        ),
    )
    library.func(
        top,
        "default",
        rec_t(entry("enum_", node_t), entry("id", library.string_type()), entry("variant", variant_t)),
        rec_t(entry("scope", scope_t), entry("tag", port_t)),
        builder.sequence(
            library.call("check_variant", arg("enum_"), arg("variant")),
            builder.if_only(
                library.nonempty(arg("enum_", "default")),
                library.panic(builder.string("default variant already set for enum "), arg("enum_", "id")),
            ),
            builder.let(
                "__tt", library.call("port_type", library.call("port_named", arg("enum_"), builder.string("tag")))
            ),
            builder.if_only(
                library.empty(builder.use("__tt")),
                library.panic(
                    builder.string("connect the tag of enum "),
                    arg("enum_", "id"),
                    builder.string(" before defining the default variant"),
                ),
            ),
            builder.let(
                "__s",
                library.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", arg("enum_", "scope")),
                        entry("id", arg("id")),
                        entry("node", arg("enum_")),
                        entry("escapable", library.true()),
                        entry("isolated", library.false()),
                        entry("take", library.true()),
                    ),
                ),
            ),
            builder.let(
                "__d",
                _n(
                    builder,
                    library,
                    builder.use("__s"),
                    builder.concatenate(arg("id"), builder.string("__tag")),
                    False,
                    kind(builder, library, "enum_tag"),
                    True,
                ),
            ),
            builder.let(
                "__t",
                _port(
                    builder,
                    library,
                    builder.use("__d"),
                    "output",
                    False,
                    _any(builder, library),
                    library.first(builder.use("__tt")),
                ),
            ),
            builder.push(
                arg("enum_", "default"),
                library.make(
                    "default",
                    entry("variant", arg("variant")),
                    entry("dummy", builder.use("__d")),
                    entry("element", builder.use("__s")),
                ),
            ),
            ret(entry("scope", builder.use("__s")), entry("tag", builder.use("__t"))),
        ),
    )

    # --- procedures ---
    library.func(
        top,
        "call",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("procedure", scope_t)),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.if_only(
                builder.not_(arg("procedure", "procedure")),
                library.panic(
                    builder.string("call "),
                    arg("id"),
                    builder.string(" targets scope "),
                    arg("procedure", "id"),
                    builder.string(" which isn't a procedure"),
                ),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, library, "call", entry("procedure", arg("procedure"))),
                ),
            ),
            ret(entry("node", builder.use("__n")), entry("output", output_port())),
        ),
    )
    library.func(
        top,
        "call_param",
        rec_t(entry("call", node_t), entry("name", library.string_type())),
        port_t,
        builder.sequence(
            builder.let(
                "__proc",
                builder.match_of(
                    arg("call", "kind"),
                    "__ck",
                    library.panic(builder.string("not a call node")),
                    entry("call", builder.field(builder.use("__ck"), "procedure")),
                ),
            ),
            builder.let("__pp", builder.record(entry("v", library.new_list(library.body_record_type("port"))))),
            builder.foreach(
                builder.field(builder.use("__proc"), "params"),
                "__x",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__x"), "name"), arg("name")),
                    builder.push(builder.field(builder.use("__pp"), "v"), builder.field(builder.use("__x"), "port")),
                ),
            ),
            builder.if_only(
                library.empty(builder.field(builder.use("__pp"), "v")),
                library.panic(
                    builder.string("procedure "),
                    builder.field(builder.use("__proc"), "id"),
                    builder.string(" has no parameter "),
                    arg("name"),
                ),
            ),
            builder.foreach(
                arg("call", "ports"),
                "__x",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__x"), "name"), arg("name")),
                    library.panic(
                        builder.string("call "),
                        arg("call", "id"),
                        builder.string(" already has parameter "),
                        arg("name"),
                        builder.string(" connected"),
                    ),
                ),
            ),
            builder.return_(
                _port(
                    builder,
                    library,
                    arg("call"),
                    arg("name"),
                    True,
                    cons(
                        builder,
                        library,
                        "exact",
                        entry(
                            "t", library.call("resolved_type", library.first(builder.field(builder.use("__pp"), "v")))
                        ),
                    ),
                    role=ROLE_READER,
                )
            ),
        ),
    )

    # --- custom nodes ---
    value_t = builder.module_builder.eval_value()
    for name, kind_tag, serial in [("serial_custom", "serial_custom", True), ("custom", "custom", False)]:
        library.func(
            top,
            name,
            rec_t(
                entry("scope", scope_t),
                entry("id", library.string_type()),
                entry("type", ref_t),
                entry("read", value_t),
                entry("write", value_t),
            ),
            rec_t(entry("node", node_t), entry("output", port_t)),
            builder.sequence(
                builder.let(
                    "__n",
                    _n(
                        builder,
                        library,
                        arg("scope"),
                        arg("id"),
                        serial,
                        kind(builder, library, kind_tag, entry("read", arg("read")), entry("write", arg("write"))),
                    ),
                ),
                ret(
                    entry("node", builder.use("__n")),
                    entry(
                        "output",
                        _port(
                            builder,
                            library,
                            builder.use("__n"),
                            "output",
                            False,
                            _any(builder, library),
                            _data(builder, library, arg("type")),
                        ),
                    ),
                ),
            ),
        )
    library.func(
        top,
        "derive",
        rec_t(
            entry("scope", scope_t), entry("id", library.string_type()), entry("type", ref_t), entry("code", value_t)
        ),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "derive", entry("code", arg("code"))),
                ),
            ),
            ret(
                entry("node", builder.use("__n")),
                entry(
                    "output",
                    _port(
                        builder,
                        library,
                        builder.use("__n"),
                        "output",
                        False,
                        _any(builder, library),
                        _data(builder, library, arg("type")),
                        role=ROLE_WRITER,
                        derived=True,
                    ),
                ),
            ),
        ),
    )
    library.func(
        top,
        "check",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("code", value_t)),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "check", entry("code", arg("code"))),
                ),
            ),
            ret(entry("node", builder.use("__n"))),
        ),
    )
    library.func(
        top,
        "computed",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("check", value_t),
            entry("compute", value_t),
        ),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "computed", entry("check", arg("check")), entry("compute", arg("compute"))),
                ),
            ),
            ret(entry("node", builder.use("__n"))),
        ),
    )
    # input/input_typed/context({node, name[, type]}): a new input port of a custom, serial custom, derive, check or
    # computed node (passed to its functions in creation order); a derive's and a check's inputs are context
    # inputs, a computed node's are derived
    unique_name = builder.foreach(
        arg("node", "ports"),
        "__x",
        builder.if_only(
            builder.equal(builder.field(builder.use("__x"), "name"), arg("name")),
            library.panic(
                builder.string("custom node "),
                arg("node", "id"),
                builder.string(" already has a port named "),
                arg("name"),
            ),
        ),
    )

    def input_port(cons_expr, context):
        role_ctx = builder.int_of(ROLE_READER)
        role = builder.match_of(
            arg("node", "kind"),
            "__ik",
            library.panic(builder.string("node "), arg("node", "id"), builder.string(" takes no inputs")),
            entry("custom", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("serial_custom", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("computed", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("derive", role_ctx),
            entry("check", role_ctx),
        )
        derived = builder.match_of(
            arg("node", "kind"),
            "__ik",
            library.false(),
            entry("computed", library.false() if context else library.true()),
        )
        return builder.sequence(
            unique_name,
            builder.return_(
                library.call(
                    "new_port",
                    builder.record(
                        entry("node", arg("node")),
                        entry("name", arg("name")),
                        entry("input", library.true()),
                        entry("cons", cons_expr),
                        entry("type", library.new_list(library.body_union_type("ptype"))),
                        entry("store", store(builder, library, "var")),
                        entry("role", role),
                        entry("derived", derived),
                    ),
                )
            ),
        )

    library.func(
        top,
        "input",
        rec_t(entry("node", node_t), entry("name", library.string_type())),
        port_t,
        input_port(_any(builder, library), False),
    )
    library.func(
        top,
        "input_typed",
        rec_t(entry("node", node_t), entry("name", library.string_type()), entry("type", ref_t)),
        port_t,
        input_port(cons(builder, library, "exact", entry("t", _data(builder, library, arg("type")))), False),
    )
    library.func(
        top,
        "context",
        rec_t(entry("node", node_t), entry("name", library.string_type())),
        port_t,
        input_port(_any(builder, library), True),
    )
    library.func(
        top,
        "assert_eq",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("a", port_t), entry("b", port_t)),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n", _n(builder, library, arg("scope"), arg("id"), False, kind(builder, library, "assert_eq"))
            ),
            builder.let(
                "__a", _port(builder, library, builder.use("__n"), "a", True, _any(builder, library), role=ROLE_READER)
            ),
            builder.let(
                "__b", _port(builder, library, builder.use("__n"), "b", True, _any(builder, library), role=ROLE_READER)
            ),
            library.call("connect", arg("a"), builder.use("__a")),
            library.call("connect", arg("b"), builder.use("__b")),
            ret(entry("node", builder.use("__n"))),
        ),
    )

    # --- transformation nodes ---
    library.func(
        top,
        "int",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("big", library.bool_type()),
            entry("signed", library.bool_type()),
        ),
        rec_t(entry("input", port_t), entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "int", entry("big", arg("big")), entry("signed", arg("signed"))),
                ),
            ),
            builder.let(
                "__in",
                _port(builder, library, builder.use("__n"), "input", True, cons(builder, library, "bytes_or_bits")),
            ),
            builder.let(
                "__out", _port(builder, library, builder.use("__n"), "output", False, cons(builder, library, "any_int"))
            ),
            ret(entry("input", builder.use("__in")), entry("output", builder.use("__out"))),
        ),
    )
    serial_in = rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("serial", port_t))
    for name, kind_tag, in_name, out_ref in [
        ("bool", "bool_", "int", lambda: ref_of(builder, library, "bool")),
        ("string_utf8", "string_utf8", "bytes", lambda: ref_of(builder, library, "string")),
    ]:
        library.func(
            top,
            name,
            serial_in,
            rec_t(entry("output", port_t)),
            builder.sequence(
                builder.let(
                    "__n", _n(builder, library, arg("scope"), arg("id"), False, kind(builder, library, kind_tag))
                ),
                builder.let(
                    "__out",
                    _port(
                        builder,
                        library,
                        builder.use("__n"),
                        "output",
                        False,
                        _any(builder, library),
                        _data(builder, library, out_ref()),
                    ),
                ),
                builder.let("__in", _port(builder, library, builder.use("__n"), in_name, True, _any(builder, library))),
                library.call("connect", arg("serial"), builder.use("__in")),
                ret(entry("output", builder.use("__out"))),
            ),
        )
    library.func(
        top,
        "float",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("serial", port_t),
            entry("big", library.bool_type()),
        ),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let("__st", library.call("port_type", arg("serial"))),
            builder.if_only(
                library.empty(builder.use("__st")),
                library.panic(
                    builder.string("float input port "),
                    library.call("port_full_name", arg("serial")),
                    builder.string(" has no type yet"),
                ),
            ),
            builder.let(
                "__bits",
                builder.match_of(
                    library.first(builder.use("__st")),
                    "__t",
                    builder.int_of(0),
                    entry(
                        "bytes",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("__t"), "n"), builder.int_of(4)),
                            builder.int_of(32),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("__t"), "n"), builder.int_of(8)),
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
                    library.call("ptype_text", library.first(builder.use("__st"))),
                    builder.string(", must be 4 or 8 bytes"),
                ),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "float_", entry("big", arg("big"))),
                ),
            ),
            builder.let(
                "__out",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, library),
                    _data(
                        builder,
                        library,
                        ref_of(builder, library, "float", builder.record(entry("bits", builder.use("__bits")))),
                    ),
                ),
            ),
            builder.let("__in", _port(builder, library, builder.use("__n"), "bytes", True, _any(builder, library))),
            library.call("connect", arg("serial"), builder.use("__in")),
            ret(entry("output", builder.use("__out"))),
        ),
    )
    library.func(
        top,
        "const_",
        rec_t(
            entry("scope", scope_t),
            entry("id", library.string_type()),
            entry("serial", port_t),
            entry("value", library.union_type("constv")),
        ),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "const_", entry("value", arg("value"))),
                ),
            ),
            builder.let("__in", _port(builder, library, builder.use("__n"), "input", True, _any(builder, library))),
            library.call("connect", arg("serial"), builder.use("__in")),
            ret(entry("node", builder.use("__n"))),
        ),
    )
    library.func(
        top,
        "object",
        rec_t(entry("scope", scope_t), entry("id", library.string_type()), entry("type", handle_t)),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(arg("type"), "kind"),
                "__hk",
                library.panic(
                    builder.string("object "),
                    arg("id"),
                    builder.string(": the type "),
                    builder.call_method_no_argument(arg("type"), "name"),
                    builder.string(" is not a struct"),
                ),
                entry("struct", builder.sequence()),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, library, "object", entry("type", arg("type"))),
                ),
            ),
            builder.let(
                "__out",
                _port(
                    builder,
                    library,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, library),
                    _data(builder, library, ref_of(builder, library, "named", arg("type"))),
                ),
            ),
            ret(entry("node", builder.use("__n")), entry("output", builder.use("__out"))),
        ),
    )
    field_t = builder.field(builder.use("tm"), "field", "type")
    obj_type = builder.match_of(
        arg("obj", "kind"),
        "__ok",
        library.panic(builder.string("not an object node")),
        entry("object", builder.field(builder.use("__ok"), "type")),
    )
    library.func(
        top,
        "field",
        rec_t(entry("obj", node_t), entry("field", field_t)),
        port_t,
        builder.sequence(
            builder.let("__h", obj_type),
            *library.any_(
                "__of",
                builder.call_method_no_argument(builder.use("__h"), "fields"),
                "__f",
                builder.equal(
                    builder.call_method_no_argument(builder.use("__f"), "id"),
                    builder.call_method_no_argument(arg("field"), "id"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__of"), "v")),
                library.panic(
                    builder.string("the field "),
                    builder.call_method_no_argument(arg("field"), "name"),
                    builder.string(" is not of the struct "),
                    builder.call_method_no_argument(builder.use("__h"), "name"),
                ),
            ),
            builder.foreach(
                arg("obj", "fields"),
                "__x",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.field(builder.use("__x"), "field"), "id"),
                        builder.call_method_no_argument(arg("field"), "id"),
                    ),
                    library.panic(
                        builder.string("object "),
                        arg("obj", "id"),
                        builder.string(" already has a field named "),
                        builder.call_method_no_argument(arg("field"), "name"),
                    ),
                ),
            ),
            builder.let(
                "__p",
                _port(
                    builder,
                    library,
                    arg("obj"),
                    builder.call_method_no_argument(arg("field"), "name"),
                    True,
                    _any(builder, library),
                    _data(builder, library, builder.call_method_no_argument(arg("field"), "type")),
                ),
            ),
            builder.push(
                arg("obj", "fields"),
                library.make("objfield", entry("field", arg("field")), entry("port", builder.use("__p"))),
            ),
            builder.return_(builder.use("__p")),
        ),
    )
    library.func(
        top,
        "root",
        rec_t(entry("scope", scope_t), entry("port", port_t)),
        None,
        builder.sequence(
            builder.if_only(
                library.nonempty(arg("scope", "root")),
                library.panic(
                    builder.string("a rust root has already been defined for this scope: "),
                    library.call("port_full_name", library.first(arg("scope", "root"))),
                ),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    library,
                    arg("scope"),
                    builder.concatenate(arg("scope", "id"), builder.string("__rust_root")),
                    False,
                    kind(builder, library, "root"),
                    True,
                ),
            ),
            builder.let("__in", _port(builder, library, builder.use("__n"), "input", True, _any(builder, library))),
            library.call("connect", arg("port"), builder.use("__in")),
            builder.push(arg("scope", "root"), builder.use("__in")),
        ),
    )
    # tag values (enum tags and const values): ints, bools, text, bytes
    for name, tag, t_ in [
        ("tag_int", "int", library.long_type()),
        ("tag_bool", "bool", library.bool_type()),
        ("tag_str", "str", library.string_type()),
    ]:
        library.func(
            top,
            name,
            t_,
            library.union_type("constv"),
            builder.sequence(
                builder.return_(
                    library.union_value("constv", tag, library.make("cv_" + tag, entry("v", builder.use("arg"))))
                )
            ),
        )
    library.func(
        top,
        "tag_bytes",
        library.ubytes_type(),
        library.union_type("constv"),
        builder.sequence(
            builder.return_(
                library.union_value("constv", "bytes", library.make("cv_bytes", entry("v", builder.use("arg"))))
            )
        ),
    )
