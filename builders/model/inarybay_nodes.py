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


def _n(builder, L, scope, id_, serial, kind_expr, internal=False):
    return L.call(
        "new_node",
        builder.record(
            entry("scope", scope),
            entry("id", id_),
            entry("serial", L.true() if serial else L.false()),
            entry("kind", kind_expr),
            entry("internal", L.true() if internal else L.false()),
        ),
    )


def _port(builder, L, node, name, input_, cons_expr, type_=None, store_expr=None, role=ROLE_NONE, derived=False):
    return L.call(
        "new_port",
        builder.record(
            entry("node", node),
            entry("name", builder.string(name) if isinstance(name, str) else name),
            entry("input", L.true() if input_ else L.false()),
            entry("cons", cons_expr),
            entry("type", L.new_list(L.ut("ptype")) if type_ is None else L.new_list(L.ut("ptype"), type_)),
            entry("store", store(builder, L, "var") if store_expr is None else store_expr),
            entry("role", builder.int_of(role)),
            entry("derived", L.true() if derived else L.false()),
        ),
    )


def _any(builder, L):
    return cons(builder, L, "any")


def _data(builder, L, ref):
    return ptype(builder, L, "data", entry("ref", ref))


def functions(builder, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    port_t = L.T("port")
    ref_t = builder.field(builder.use("tm"), "ref", "type")
    handle_t = builder.field(builder.use("tm"), "handle", "type")
    arg = L.arg

    def rec_t(*fields):
        return builder.record(*fields)

    sid = rec_t(entry("scope", scope_t), entry("id", L.str_t()))

    def ret(*fields):
        return builder.return_(builder.record(*fields))

    # --- schema, scopes, procedures ---
    L.func(
        top,
        "schema",
        builder.tuple(),
        L.T("schema"),
        builder.sequence(
            builder.return_(
                L.mk(
                    "schema",
                    entry("uid", L.uniq()),
                    entry("seq", L.new_list(L.int_t(), builder.int_of(0))),
                    entry("tops", L.new_list(L.rt("scope"))),
                    entry("procs", L.new_list(L.rt("scope"))),
                )
            )
        ),
    )
    L.func(
        top,
        "scope",
        rec_t(
            entry("schema", L.T("schema")),
            entry("id", L.str_t()),
            entry("prefix", L.str_t()),
            entry("read", L.bool_t()),
            entry("write", L.bool_t()),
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
                            L.panic(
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
                L.call(
                    "new_scope",
                    arg("schema"),
                    arg("id"),
                    L.some(
                        L.rt("config"),
                        L.mk(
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
    L.func(
        top,
        "procedure",
        rec_t(entry("schema", L.T("schema")), entry("id", L.str_t())),
        scope_t,
        builder.sequence(
            builder.foreach(
                arg("schema", "procs"),
                "__o",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__o"), "id"), arg("id")),
                    L.panic(builder.string("procedure id "), arg("id"), builder.string(" is not unique")),
                ),
            ),
            builder.let(
                "__s", L.call("new_scope", arg("schema"), arg("id"), L.none(L.rt("config")), arg("schema", "seq"))
            ),
            builder.module_builder.set(builder.field(builder.use("__s"), "procedure"), L.true()),
            builder.push(arg("schema", "procs"), builder.use("__s")),
            builder.return_(builder.use("__s")),
        ),
    )
    L.func(
        top,
        "param",
        rec_t(entry("scope", scope_t), entry("name", L.str_t()), entry("type", ref_t)),
        port_t,
        builder.sequence(
            builder.if_only(
                builder.not_(arg("scope", "procedure")),
                L.panic(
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
                    L.panic(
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
                    L,
                    arg("scope"),
                    builder.concatenate(builder.string("param__"), arg("name")),
                    False,
                    kind(builder, L, "param", entry("name", arg("name"))),
                    True,
                ),
            ),
            builder.let(
                "__p",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, L),
                    _data(builder, L, arg("type")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            builder.push(
                arg("scope", "params"), L.mk("param", entry("name", arg("name")), entry("port", builder.use("__p")))
            ),
            builder.return_(builder.use("__p")),
        ),
    )

    # --- fixed ranges ---
    range_t = L.T("range")
    L.func(
        top,
        "make_range",
        rec_t(entry("node", node_t), entry("cursor", L.int_t()), entry("msb", L.bool_t())),
        range_t,
        builder.sequence(
            builder.return_(
                L.mk(
                    "range",
                    entry("node", arg("node")),
                    entry("cursor", L.new_list(L.int_t(), arg("cursor"))),
                    entry("msb", arg("msb")),
                )
            )
        ),
    )
    L.func(
        top,
        "fixed_range",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("bytes", L.int_t())),
        range_t,
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, L, "fixed_range", entry("len", arg("bytes"))),
                ),
            ),
            builder.return_(
                L.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.use("__n")), entry("cursor", builder.int_of(0)), entry("msb", L.false())
                    ),
                )
            ),
        ),
    )
    # sub_port({range, start, bytes, bits}): a port onto the range's bits from `start` (bits from the range's
    # start), `bytes` bytes and `bits` bits long: a fixed byte array when byte-aligned whole bytes, else a bit field
    seg_len = builder.field(builder.use("__fr"), "len")
    L.func(
        top,
        "sub_port",
        rec_t(entry("range", range_t), entry("start", L.int_t()), entry("bytes", L.int_t()), entry("bits", L.int_t())),
        port_t,
        builder.sequence(
            builder.let("__node", arg("range", "node")),
            builder.let(
                "__fr",
                builder.match_of(
                    builder.field(builder.use("__node"), "kind"),
                    "__k",
                    L.panic(builder.string("not a fixed range")),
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
                L.panic(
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
                L.panic(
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
                    L.and_(
                        builder.equal(arg("bits"), builder.int_of(0)),
                        builder.equal(builder.use("__si"), builder.int_of(0)),
                    ),
                    L.block(
                        "__b1",
                        builder.let("__t", ptype(builder, L, "bytes", entry("n", arg("bytes")))),
                        _port(
                            builder,
                            L,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            cons(builder, L, "exact", entry("t", builder.use("__t"))),
                            builder.use("__t"),
                            store(
                                builder,
                                L,
                                "slice",
                                entry("seg", builder.use("__node")),
                                entry("seg_len", seg_len),
                                entry("start", builder.use("__sb")),
                                entry("len", arg("bytes")),
                            ),
                        ),
                    ),
                    L.block(
                        "__b2",
                        builder.if_only(
                            builder.module_builder.operator_gt(builder.use("__len"), builder.int_of(64)),
                            L.panic(
                                builder.string("bit field of "),
                                builder.field(builder.use("__node"), "id"),
                                builder.string(" is "),
                                builder.to_string(builder.use("__len")),
                                builder.string(" bits but at most 64 are supported"),
                            ),
                        ),
                        builder.let("__t", ptype(builder, L, "bits", entry("n", builder.use("__len")))),
                        _port(
                            builder,
                            L,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            cons(builder, L, "exact", entry("t", builder.use("__t"))),
                            builder.use("__t"),
                            store(
                                builder,
                                L,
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
                L.mk(
                    "sub",
                    entry("start", arg("start")),
                    entry("len", builder.use("__len")),
                    entry("port", builder.use("__p")),
                ),
            ),
            builder.return_(builder.use("__p")),
        ),
    )
    L.func(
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
                    L.panic(builder.string("not a fixed range")),
                    entry("fixed_range", builder.field(builder.use("__k"), "len")),
                ),
            ),
            builder.return_(
                L.call(
                    "sub_port",
                    builder.record(
                        entry(
                            "range",
                            L.call(
                                "make_range",
                                builder.record(
                                    entry("node", builder.field(builder.use("arg"), "node")),
                                    entry("cursor", builder.int_of(0)),
                                    entry("msb", L.false()),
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
    L.func(
        top,
        "range_msb_first",
        range_t,
        range_t,
        builder.sequence(
            builder.return_(
                L.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.field(builder.use("arg"), "node")),
                        entry("cursor", L.first(builder.field(builder.use("arg"), "cursor"))),
                        entry("msb", L.true()),
                    ),
                )
            )
        ),
    )
    L.func(
        top,
        "range_sub",
        rec_t(entry("range", range_t), entry("bytes", L.int_t()), entry("bits", L.int_t())),
        port_t,
        builder.sequence(
            builder.let("__start", L.first(arg("range", "cursor"))),
            builder.let(
                "__p",
                L.call(
                    "sub_port",
                    builder.record(
                        entry("range", arg("range")),
                        entry("start", builder.use("__start")),
                        entry("bytes", arg("bytes")),
                        entry("bits", arg("bits")),
                    ),
                ),
            ),
            L.set_at(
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
    L.func(
        top,
        "range_sub_at",
        rec_t(
            entry("range", range_t),
            entry("start_bytes", L.int_t()),
            entry("start_bits", L.int_t()),
            entry("bytes", L.int_t()),
            entry("bits", L.int_t()),
        ),
        port_t,
        builder.sequence(
            builder.return_(
                L.call(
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
    L.func(
        top,
        "align",
        rec_t(
            entry("scope", scope_t), entry("id", L.str_t()), entry("shift", L.int_t()), entry("alignment", L.int_t())
        ),
        None,
        builder.sequence(
            builder.if_only(
                builder.module_builder.operator_lt(arg("alignment"), builder.int_of(1)),
                L.panic(builder.string("alignment must be at least 1")),
            ),
            _n(
                builder,
                L,
                arg("scope"),
                arg("id"),
                True,
                kind(builder, L, "align", entry("shift", arg("shift")), entry("alignment", arg("alignment"))),
            ),
        ),
    )

    def bytes_out(node):
        return _port(
            builder, L, node, "output", False, _any(builder, L), _data(builder, L, ref_of(builder, L, "bytes"))
        )

    L.func(
        top,
        "dynamic_bytes",
        sid,
        rec_t(entry("len", port_t), entry("output", port_t)),
        builder.sequence(
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "dynamic_bytes"))),
            builder.let(
                "__len", _port(builder, L, builder.use("__n"), "len", True, cons(builder, L, "any_int"), derived=True)
            ),
            ret(entry("len", builder.use("__len")), entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    L.func(
        top,
        "delimited_bytes",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("delimiter", L.ubytes_t())),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.if_only(
                L.empty(arg("delimiter")),
                L.panic(builder.string("delimiter for "), arg("id"), builder.string(" must not be empty")),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, L, "delimited_bytes", entry("delimiter", arg("delimiter"))),
                ),
            ),
            ret(entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    L.func(
        top,
        "remaining_bytes",
        sid,
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "remaining_bytes"))),
            ret(entry("output", bytes_out(builder.use("__n")))),
        ),
    )
    L.func(
        top,
        "varint",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("zigzag", L.bool_t())),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, L, "varint", entry("zigzag", arg("zigzag"))),
                ),
            ),
            ret(
                entry(
                    "output",
                    _port(
                        builder,
                        L,
                        builder.use("__n"),
                        "output",
                        False,
                        _any(builder, L),
                        _data(
                            builder,
                            L,
                            ref_of(
                                builder,
                                L,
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
    L.func(
        top,
        "element_scope",
        builder.tuple(scope_t, L.str_t()),
        scope_t,
        builder.sequence(
            builder.return_(
                L.call(
                    "new_scope",
                    builder.field(L.argn(0), "schema"),
                    builder.concatenate(L.argn(1), builder.string("__scope")),
                    L.none(L.rt("config")),
                    builder.field(L.argn(0), "seq"),
                )
            )
        ),
    )
    # add_element({node, element, escapable, isolated, take}): the element scope nested in the node's scope
    L.func(
        top,
        "add_element",
        rec_t(
            entry("node", node_t),
            entry("element", scope_t),
            entry("escapable", L.bool_t()),
            entry("isolated", L.bool_t()),
            entry("take", L.bool_t()),
        ),
        None,
        builder.sequence(
            builder.push(
                arg("element", "parent"),
                L.mk(
                    "parent",
                    entry("scope", arg("node", "scope")),
                    entry("node", arg("node")),
                    entry("escapable", arg("escapable")),
                    entry("isolated", arg("isolated")),
                ),
            ),
            builder.push(arg("node", "element"), arg("element")),
            builder.if_only(arg("take"), L.call("take_id", arg("node", "scope"), arg("element", "id"))),
        ),
    )

    def attach(escapable, isolated, take):
        return L.call(
            "add_element",
            builder.record(
                entry("node", builder.use("__n")),
                entry("element", builder.use("__el")),
                entry("escapable", L.true() if escapable else L.false()),
                entry("isolated", L.true() if isolated else L.false()),
                entry("take", L.true() if take else L.false()),
            ),
        )

    output_port = lambda: _port(builder, L, builder.use("__n"), "output", False, _any(builder, L))  # noqa: E731
    for name, mode, extra_arg in [
        ("dynamic_array", 0, None),
        ("fixed_array", 1, ("count", L.int_t())),
        ("remaining_array", 2, None),
        ("array_until", 3, None),
    ]:
        arg_fields = [entry("scope", scope_t), entry("id", L.str_t())] + ([entry(*extra_arg)] if extra_arg else [])
        ret_fields = [entry("node", node_t)]
        if mode == 0:
            ret_fields.append(entry("len", port_t))
        ret_fields += [entry("output", port_t), entry("element", scope_t)]
        if mode == 3:
            ret_fields.append(entry("stop", port_t))
        stmts = [builder.let("__el", L.call("element_scope", arg("scope"), arg("id")))]
        if mode == 3:
            stmts += [
                builder.let(
                    "__sn",
                    _n(
                        builder,
                        L,
                        builder.use("__el"),
                        builder.concatenate(arg("id"), builder.string("__stop")),
                        False,
                        kind(builder, L, "stop"),
                        True,
                    ),
                ),
                builder.let(
                    "__stop",
                    _port(
                        builder,
                        L,
                        builder.use("__sn"),
                        "stop",
                        True,
                        cons(builder, L, "exact", entry("t", _data(builder, L, ref_of(builder, L, "bool")))),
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
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, L, "array", entry("mode", builder.int_of(mode)), entry("count", count)),
                ),
            ),
            attach(False, False, False),
        ]
        rets = [entry("node", builder.use("__n"))]
        if mode == 0:
            stmts.append(
                builder.let(
                    "__len",
                    _port(builder, L, builder.use("__n"), "len", True, cons(builder, L, "any_int"), derived=True),
                )
            )
            rets.append(entry("len", builder.use("__len")))
        stmts.append(builder.let("__out", output_port()))
        rets += [entry("output", builder.use("__out")), entry("element", builder.use("__el"))]
        if mode == 3:
            rets.append(entry("stop", builder.use("__stop")))
        L.func(top, name, rec_t(*arg_fields), rec_t(*ret_fields), builder.sequence(*stmts, ret(*rets)))
    L.func(
        top,
        "captured",
        sid,
        rec_t(entry("bytes", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "captured"))),
            attach(True, False, True),
            builder.let(
                "__b",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "bytes",
                    False,
                    _any(builder, L),
                    _data(builder, L, ref_of(builder, L, "bytes")),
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
        L.func(
            top,
            name,
            sid,
            rec_t(entry("pos", port_t), entry("output", port_t), entry("element", scope_t)),
            builder.sequence(
                builder.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
                builder.let(
                    "__n",
                    _n(
                        builder,
                        L,
                        arg("scope"),
                        arg("id"),
                        True,
                        kind(builder, L, "at", entry("end", L.true() if end else L.false())),
                    ),
                ),
                attach(True, False, True),
                builder.let(
                    "__pos",
                    _port(builder, L, builder.use("__n"), "pos", True, cons(builder, L, "any_int"), role=ROLE_READER),
                ),
                builder.let("__out", output_port()),
                ret(
                    entry("pos", builder.use("__pos")),
                    entry("output", builder.use("__out")),
                    entry("element", builder.use("__el")),
                ),
            ),
        )
    L.func(
        top,
        "scan_back",
        rec_t(
            entry("scope", scope_t),
            entry("id", L.str_t()),
            entry("signature", L.ubytes_t()),
            entry("max_distance", L.long_t()),
        ),
        rec_t(entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.if_only(
                L.empty(arg("signature")),
                L.panic(builder.string("scan_back "), arg("id"), builder.string(" has an empty signature")),
            ),
            builder.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(
                        builder,
                        L,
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
    L.func(
        top,
        "option",
        sid,
        rec_t(entry("present", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "option"))),
            attach(True, False, True),
            builder.let(
                "__pr",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "present",
                    True,
                    cons(builder, L, "exact", entry("t", _data(builder, L, ref_of(builder, L, "bool")))),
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
    L.func(
        top,
        "sized",
        sid,
        rec_t(entry("len", port_t), entry("output", port_t), entry("element", scope_t)),
        builder.sequence(
            builder.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "sized"))),
            attach(True, True, True),
            builder.let(
                "__len", _port(builder, L, builder.use("__n"), "len", True, cons(builder, L, "any_int"), derived=True)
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
    L.func(
        top,
        "enum_",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("type", handle_t)),
        rec_t(entry("node", node_t), entry("tag", port_t), entry("output", port_t)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(arg("type"), "kind"),
                "__hk",
                L.panic(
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
                _n(builder, L, arg("scope"), arg("id"), True, kind(builder, L, "enum_", entry("type", arg("type")))),
            ),
            builder.let("__tag", _port(builder, L, builder.use("__n"), "tag", True, _any(builder, L), derived=True)),
            builder.let(
                "__out",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, L),
                    _data(builder, L, ref_of(builder, L, "named", arg("type"))),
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
        L.arg("enum_", "kind"),
        "__ek",
        L.panic(builder.string("not an enum node")),
        entry("enum_", builder.field(builder.use("__ek"), "type")),
    )
    # check_variant((enum node, variant handle)): the variant is the enum type's and not taken yet
    L.func(
        top,
        "check_variant",
        builder.tuple(node_t, builder.field(builder.use("tm"), "variant", "type")),
        None,
        builder.sequence(
            builder.let(
                "__h",
                builder.match_of(
                    builder.field(L.argn(0), "kind"),
                    "__ek",
                    L.panic(builder.string("not an enum node")),
                    entry("enum_", builder.field(builder.use("__ek"), "type")),
                ),
            ),
            *L.any_(
                "__of",
                builder.call_method_no_argument(builder.use("__h"), "variants"),
                "__v",
                builder.equal(
                    builder.call_method_no_argument(builder.use("__v"), "id"),
                    builder.call_method_no_argument(L.argn(1), "id"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__of"), "v")),
                L.panic(
                    builder.string("the variant "),
                    builder.call_method_no_argument(L.argn(1), "name"),
                    builder.string(" is not of the union "),
                    builder.call_method_no_argument(builder.use("__h"), "name"),
                ),
            ),
            *L.any_(
                "__dup",
                builder.field(L.argn(0), "variants"),
                "__v",
                builder.equal(
                    builder.call_method_no_argument(builder.field(builder.use("__v"), "variant"), "id"),
                    builder.call_method_no_argument(L.argn(1), "id"),
                ),
            ),
            builder.foreach(
                builder.field(L.argn(0), "default"),
                "__d",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.field(builder.use("__d"), "variant"), "id"),
                        builder.call_method_no_argument(L.argn(1), "id"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("__dup"), "v"), L.true()),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__dup"), "v"),
                L.panic(
                    builder.string("enum "),
                    builder.field(L.argn(0), "id"),
                    builder.string(" already has a variant named "),
                    builder.call_method_no_argument(L.argn(1), "name"),
                ),
            ),
        ),
    )
    del enum_type
    variant_t = builder.field(builder.use("tm"), "variant", "type")
    L.func(
        top,
        "variant",
        rec_t(
            entry("enum_", node_t), entry("id", L.str_t()), entry("variant", variant_t), entry("tag", L.UT("constv"))
        ),
        scope_t,
        builder.sequence(
            L.call("check_variant", arg("enum_"), arg("variant")),
            builder.let(
                "__s",
                L.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", arg("enum_", "scope")),
                        entry("id", arg("id")),
                        entry("node", arg("enum_")),
                        entry("escapable", L.true()),
                        entry("isolated", L.false()),
                        entry("take", L.true()),
                    ),
                ),
            ),
            builder.push(
                arg("enum_", "variants"),
                L.mk(
                    "variant",
                    entry("variant", arg("variant")),
                    entry("tag", arg("tag")),
                    entry("element", L.new_list(L.rt("scope"), builder.use("__s"))),
                ),
            ),
            builder.return_(builder.use("__s")),
        ),
    )
    L.func(
        top,
        "variant_unit",
        rec_t(entry("enum_", node_t), entry("variant", variant_t), entry("tag", L.UT("constv"))),
        None,
        builder.sequence(
            L.call("check_variant", arg("enum_"), arg("variant")),
            builder.push(
                arg("enum_", "variants"),
                L.mk(
                    "variant",
                    entry("variant", arg("variant")),
                    entry("tag", arg("tag")),
                    entry("element", L.new_list(L.rt("scope"))),
                ),
            ),
        ),
    )
    L.func(
        top,
        "default",
        rec_t(entry("enum_", node_t), entry("id", L.str_t()), entry("variant", variant_t)),
        rec_t(entry("scope", scope_t), entry("tag", port_t)),
        builder.sequence(
            L.call("check_variant", arg("enum_"), arg("variant")),
            builder.if_only(
                L.nonempty(arg("enum_", "default")),
                L.panic(builder.string("default variant already set for enum "), arg("enum_", "id")),
            ),
            builder.let("__tt", L.call("port_type", L.call("port_named", arg("enum_"), builder.string("tag")))),
            builder.if_only(
                L.empty(builder.use("__tt")),
                L.panic(
                    builder.string("connect the tag of enum "),
                    arg("enum_", "id"),
                    builder.string(" before defining the default variant"),
                ),
            ),
            builder.let(
                "__s",
                L.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", arg("enum_", "scope")),
                        entry("id", arg("id")),
                        entry("node", arg("enum_")),
                        entry("escapable", L.true()),
                        entry("isolated", L.false()),
                        entry("take", L.true()),
                    ),
                ),
            ),
            builder.let(
                "__d",
                _n(
                    builder,
                    L,
                    builder.use("__s"),
                    builder.concatenate(arg("id"), builder.string("__tag")),
                    False,
                    kind(builder, L, "enum_tag"),
                    True,
                ),
            ),
            builder.let(
                "__t",
                _port(builder, L, builder.use("__d"), "output", False, _any(builder, L), L.first(builder.use("__tt"))),
            ),
            builder.push(
                arg("enum_", "default"),
                L.mk(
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
    L.func(
        top,
        "call",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("procedure", scope_t)),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.if_only(
                builder.not_(arg("procedure", "procedure")),
                L.panic(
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
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(builder, L, "call", entry("procedure", arg("procedure"))),
                ),
            ),
            ret(entry("node", builder.use("__n")), entry("output", output_port())),
        ),
    )
    L.func(
        top,
        "call_param",
        rec_t(entry("call", node_t), entry("name", L.str_t())),
        port_t,
        builder.sequence(
            builder.let(
                "__proc",
                builder.match_of(
                    arg("call", "kind"),
                    "__ck",
                    L.panic(builder.string("not a call node")),
                    entry("call", builder.field(builder.use("__ck"), "procedure")),
                ),
            ),
            builder.let("__pp", builder.record(entry("v", L.new_list(L.rt("port"))))),
            builder.foreach(
                builder.field(builder.use("__proc"), "params"),
                "__x",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__x"), "name"), arg("name")),
                    builder.push(builder.field(builder.use("__pp"), "v"), builder.field(builder.use("__x"), "port")),
                ),
            ),
            builder.if_only(
                L.empty(builder.field(builder.use("__pp"), "v")),
                L.panic(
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
                    L.panic(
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
                    L,
                    arg("call"),
                    arg("name"),
                    True,
                    cons(
                        builder,
                        L,
                        "exact",
                        entry("t", L.call("resolved_type", L.first(builder.field(builder.use("__pp"), "v")))),
                    ),
                    role=ROLE_READER,
                )
            ),
        ),
    )

    # --- custom nodes ---
    value_t = builder.module_builder.eval_value()
    for name, kind_tag, serial in [("serial_custom", "serial_custom", True), ("custom", "custom", False)]:
        L.func(
            top,
            name,
            rec_t(
                entry("scope", scope_t),
                entry("id", L.str_t()),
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
                        L,
                        arg("scope"),
                        arg("id"),
                        serial,
                        kind(builder, L, kind_tag, entry("read", arg("read")), entry("write", arg("write"))),
                    ),
                ),
                ret(
                    entry("node", builder.use("__n")),
                    entry(
                        "output",
                        _port(
                            builder,
                            L,
                            builder.use("__n"),
                            "output",
                            False,
                            _any(builder, L),
                            _data(builder, L, arg("type")),
                        ),
                    ),
                ),
            ),
        )
    L.func(
        top,
        "derive",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("type", ref_t), entry("code", value_t)),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, "derive", entry("code", arg("code")))),
            ),
            ret(
                entry("node", builder.use("__n")),
                entry(
                    "output",
                    _port(
                        builder,
                        L,
                        builder.use("__n"),
                        "output",
                        False,
                        _any(builder, L),
                        _data(builder, L, arg("type")),
                        role=ROLE_WRITER,
                        derived=True,
                    ),
                ),
            ),
        ),
    )
    L.func(
        top,
        "check",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("code", value_t)),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, "check", entry("code", arg("code")))),
            ),
            ret(entry("node", builder.use("__n"))),
        ),
    )
    L.func(
        top,
        "computed",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("check", value_t), entry("compute", value_t)),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, L, "computed", entry("check", arg("check")), entry("compute", arg("compute"))),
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
            L.panic(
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
            L.panic(builder.string("node "), arg("node", "id"), builder.string(" takes no inputs")),
            entry("custom", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("serial_custom", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("computed", role_ctx if context else builder.int_of(ROLE_NONE)),
            entry("derive", role_ctx),
            entry("check", role_ctx),
        )
        derived = builder.match_of(
            arg("node", "kind"), "__ik", L.false(), entry("computed", L.false() if context else L.true())
        )
        return builder.sequence(
            unique_name,
            builder.return_(
                L.call(
                    "new_port",
                    builder.record(
                        entry("node", arg("node")),
                        entry("name", arg("name")),
                        entry("input", L.true()),
                        entry("cons", cons_expr),
                        entry("type", L.new_list(L.ut("ptype"))),
                        entry("store", store(builder, L, "var")),
                        entry("role", role),
                        entry("derived", derived),
                    ),
                )
            ),
        )

    L.func(
        top,
        "input",
        rec_t(entry("node", node_t), entry("name", L.str_t())),
        port_t,
        input_port(_any(builder, L), False),
    )
    L.func(
        top,
        "input_typed",
        rec_t(entry("node", node_t), entry("name", L.str_t()), entry("type", ref_t)),
        port_t,
        input_port(cons(builder, L, "exact", entry("t", _data(builder, L, arg("type")))), False),
    )
    L.func(
        top,
        "context",
        rec_t(entry("node", node_t), entry("name", L.str_t())),
        port_t,
        input_port(_any(builder, L), True),
    )
    L.func(
        top,
        "assert_eq",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("a", port_t), entry("b", port_t)),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let("__n", _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, "assert_eq"))),
            builder.let("__a", _port(builder, L, builder.use("__n"), "a", True, _any(builder, L), role=ROLE_READER)),
            builder.let("__b", _port(builder, L, builder.use("__n"), "b", True, _any(builder, L), role=ROLE_READER)),
            L.call("connect", arg("a"), builder.use("__a")),
            L.call("connect", arg("b"), builder.use("__b")),
            ret(entry("node", builder.use("__n"))),
        ),
    )

    # --- transformation nodes ---
    L.func(
        top,
        "int",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("big", L.bool_t()), entry("signed", L.bool_t())),
        rec_t(entry("input", port_t), entry("output", port_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(builder, L, "int", entry("big", arg("big")), entry("signed", arg("signed"))),
                ),
            ),
            builder.let(
                "__in", _port(builder, L, builder.use("__n"), "input", True, cons(builder, L, "bytes_or_bits"))
            ),
            builder.let("__out", _port(builder, L, builder.use("__n"), "output", False, cons(builder, L, "any_int"))),
            ret(entry("input", builder.use("__in")), entry("output", builder.use("__out"))),
        ),
    )
    serial_in = rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("serial", port_t))
    for name, kind_tag, in_name, out_ref in [
        ("bool", "bool_", "int", lambda: ref_of(builder, L, "bool")),
        ("string_utf8", "string_utf8", "bytes", lambda: ref_of(builder, L, "string")),
    ]:
        L.func(
            top,
            name,
            serial_in,
            rec_t(entry("output", port_t)),
            builder.sequence(
                builder.let("__n", _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, kind_tag))),
                builder.let(
                    "__out",
                    _port(
                        builder, L, builder.use("__n"), "output", False, _any(builder, L), _data(builder, L, out_ref())
                    ),
                ),
                builder.let("__in", _port(builder, L, builder.use("__n"), in_name, True, _any(builder, L))),
                L.call("connect", arg("serial"), builder.use("__in")),
                ret(entry("output", builder.use("__out"))),
            ),
        )
    L.func(
        top,
        "float",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("serial", port_t), entry("big", L.bool_t())),
        rec_t(entry("output", port_t)),
        builder.sequence(
            builder.let("__st", L.call("port_type", arg("serial"))),
            builder.if_only(
                L.empty(builder.use("__st")),
                L.panic(
                    builder.string("float input port "),
                    L.call("port_full_name", arg("serial")),
                    builder.string(" has no type yet"),
                ),
            ),
            builder.let(
                "__bits",
                builder.match_of(
                    L.first(builder.use("__st")),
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
                L.panic(
                    builder.string("unsupported float input type "),
                    L.call("ptype_text", L.first(builder.use("__st"))),
                    builder.string(", must be 4 or 8 bytes"),
                ),
            ),
            builder.let(
                "__n",
                _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, "float_", entry("big", arg("big")))),
            ),
            builder.let(
                "__out",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, L),
                    _data(
                        builder, L, ref_of(builder, L, "float", builder.record(entry("bits", builder.use("__bits"))))
                    ),
                ),
            ),
            builder.let("__in", _port(builder, L, builder.use("__n"), "bytes", True, _any(builder, L))),
            L.call("connect", arg("serial"), builder.use("__in")),
            ret(entry("output", builder.use("__out"))),
        ),
    )
    L.func(
        top,
        "const_",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("serial", port_t), entry("value", L.UT("constv"))),
        rec_t(entry("node", node_t)),
        builder.sequence(
            builder.let(
                "__n",
                _n(
                    builder, L, arg("scope"), arg("id"), False, kind(builder, L, "const_", entry("value", arg("value")))
                ),
            ),
            builder.let("__in", _port(builder, L, builder.use("__n"), "input", True, _any(builder, L))),
            L.call("connect", arg("serial"), builder.use("__in")),
            ret(entry("node", builder.use("__n"))),
        ),
    )
    L.func(
        top,
        "object",
        rec_t(entry("scope", scope_t), entry("id", L.str_t()), entry("type", handle_t)),
        rec_t(entry("node", node_t), entry("output", port_t)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(arg("type"), "kind"),
                "__hk",
                L.panic(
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
                _n(builder, L, arg("scope"), arg("id"), False, kind(builder, L, "object", entry("type", arg("type")))),
            ),
            builder.let(
                "__out",
                _port(
                    builder,
                    L,
                    builder.use("__n"),
                    "output",
                    False,
                    _any(builder, L),
                    _data(builder, L, ref_of(builder, L, "named", arg("type"))),
                ),
            ),
            ret(entry("node", builder.use("__n")), entry("output", builder.use("__out"))),
        ),
    )
    field_t = builder.field(builder.use("tm"), "field", "type")
    obj_type = builder.match_of(
        arg("obj", "kind"),
        "__ok",
        L.panic(builder.string("not an object node")),
        entry("object", builder.field(builder.use("__ok"), "type")),
    )
    L.func(
        top,
        "field",
        rec_t(entry("obj", node_t), entry("field", field_t)),
        port_t,
        builder.sequence(
            builder.let("__h", obj_type),
            *L.any_(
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
                L.panic(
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
                    L.panic(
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
                    L,
                    arg("obj"),
                    builder.call_method_no_argument(arg("field"), "name"),
                    True,
                    _any(builder, L),
                    _data(builder, L, builder.call_method_no_argument(arg("field"), "type")),
                ),
            ),
            builder.push(
                arg("obj", "fields"), L.mk("objfield", entry("field", arg("field")), entry("port", builder.use("__p")))
            ),
            builder.return_(builder.use("__p")),
        ),
    )
    L.func(
        top,
        "root",
        rec_t(entry("scope", scope_t), entry("port", port_t)),
        None,
        builder.sequence(
            builder.if_only(
                L.nonempty(arg("scope", "root")),
                L.panic(
                    builder.string("a rust root has already been defined for this scope: "),
                    L.call("port_full_name", L.first(arg("scope", "root"))),
                ),
            ),
            builder.let(
                "__n",
                _n(
                    builder,
                    L,
                    arg("scope"),
                    builder.concatenate(arg("scope", "id"), builder.string("__rust_root")),
                    False,
                    kind(builder, L, "root"),
                    True,
                ),
            ),
            builder.let("__in", _port(builder, L, builder.use("__n"), "input", True, _any(builder, L))),
            L.call("connect", arg("port"), builder.use("__in")),
            builder.push(arg("scope", "root"), builder.use("__in")),
        ),
    )
    # tag values (enum tags and const values): ints, bools, text, bytes
    for name, tag, t_ in [
        ("tag_int", "int", L.long_t()),
        ("tag_bool", "bool", L.bool_t()),
        ("tag_str", "str", L.str_t()),
    ]:
        L.func(
            top,
            name,
            t_,
            L.UT("constv"),
            builder.sequence(builder.return_(L.uv("constv", tag, L.mk("cv_" + tag, entry("v", builder.use("arg")))))),
        )
    L.func(
        top,
        "tag_bytes",
        L.ubytes_t(),
        L.UT("constv"),
        builder.sequence(builder.return_(L.uv("constv", "bytes", L.mk("cv_bytes", entry("v", builder.use("arg")))))),
    )
