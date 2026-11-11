"""inarybay.atz, part two: the schema-building functions (the crate's `Schema`, `Scope`, `Serial`, `Range` and node
constructors). See inarybay.py for the module's description."""

from ..eco_mb import p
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


def _n(e, L, scope, id_, serial, kind_expr, internal=False):
    return L.call(
        "new_node",
        e.rec(
            p("scope", scope),
            p("id", id_),
            p("serial", L.true() if serial else L.false()),
            p("kind", kind_expr),
            p("internal", L.true() if internal else L.false()),
        ),
    )


def _port(e, L, node, name, input_, cons_expr, type_=None, store_expr=None, role=ROLE_NONE, derived=False):
    return L.call(
        "new_port",
        e.rec(
            p("node", node),
            p("name", e.s(name) if isinstance(name, str) else name),
            p("input", L.true() if input_ else L.false()),
            p("cons", cons_expr),
            p("type", L.new_list(L.ut("ptype")) if type_ is None else L.new_list(L.ut("ptype"), type_)),
            p("store", store(e, L, "var") if store_expr is None else store_expr),
            p("role", e.int_of(role)),
            p("derived", L.true() if derived else L.false()),
        ),
    )


def _any(e, L):
    return cons(e, L, "any")


def _data(e, L, ref):
    return ptype(e, L, "data", p("ref", ref))


def functions(e, L, top):
    scope_t = L.T("scope")
    node_t = L.T("node")
    port_t = L.T("port")
    ref_t = e.fld(e.v("tm"), "ref", "type")
    handle_t = e.fld(e.v("tm"), "handle", "type")
    arg = L.arg

    def rec_t(*fields):
        return e.rec(*fields)

    sid = rec_t(p("scope", scope_t), p("id", L.str_t()))

    def ret(*fields):
        return e.ret(e.rec(*fields))

    # --- schema, scopes, procedures ---
    L.func(
        top,
        "schema",
        e.tup(),
        L.T("schema"),
        e.seq(
            e.ret(
                L.mk(
                    "schema",
                    p("uid", L.uniq()),
                    p("seq", L.new_list(L.int_t(), e.int_of(0))),
                    p("tops", L.new_list(L.rt("scope"))),
                    p("procs", L.new_list(L.rt("scope"))),
                )
            )
        ),
    )
    L.func(
        top,
        "scope",
        rec_t(
            p("schema", L.T("schema")),
            p("id", L.str_t()),
            p("prefix", L.str_t()),
            p("read", L.bool_t()),
            p("write", L.bool_t()),
        ),
        scope_t,
        e.seq(
            e.foreach(
                arg("schema", "tops"),
                "__o",
                e.match_of(
                    e.fld(e.v("__o"), "config"),
                    "__c",
                    None,
                    p(
                        "some",
                        e.if_only(
                            e.eq(e.fld(e.v("__c"), "prefix"), arg("prefix")),
                            L.panic(e.s("the prefix for top level scope "), arg("id"), e.s(" is not unique")),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            e.let(
                "__s",
                L.call(
                    "new_scope",
                    arg("schema"),
                    arg("id"),
                    L.some(
                        L.rt("config"),
                        L.mk("config", p("prefix", arg("prefix")), p("read", arg("read")), p("write", arg("write"))),
                    ),
                    arg("schema", "seq"),
                ),
            ),
            e.push(arg("schema", "tops"), e.v("__s")),
            e.ret(e.v("__s")),
        ),
    )
    L.func(
        top,
        "procedure",
        rec_t(p("schema", L.T("schema")), p("id", L.str_t())),
        scope_t,
        e.seq(
            e.foreach(
                arg("schema", "procs"),
                "__o",
                e.if_only(
                    e.eq(e.fld(e.v("__o"), "id"), arg("id")),
                    L.panic(e.s("procedure id "), arg("id"), e.s(" is not unique")),
                ),
            ),
            e.let("__s", L.call("new_scope", arg("schema"), arg("id"), L.none(L.rt("config")), arg("schema", "seq"))),
            e.mb.set(e.fld(e.v("__s"), "procedure"), L.true()),
            e.push(arg("schema", "procs"), e.v("__s")),
            e.ret(e.v("__s")),
        ),
    )
    L.func(
        top,
        "param",
        rec_t(p("scope", scope_t), p("name", L.str_t()), p("type", ref_t)),
        port_t,
        e.seq(
            e.if_only(
                e.not_(arg("scope", "procedure")),
                L.panic(
                    e.s("parameters can only be declared on procedures, but "), arg("scope", "id"), e.s(" isn't one")
                ),
            ),
            e.foreach(
                arg("scope", "params"),
                "__x",
                e.if_only(
                    e.eq(e.fld(e.v("__x"), "name"), arg("name")),
                    L.panic(e.s("procedure "), arg("scope", "id"), e.s(" already has a parameter named "), arg("name")),
                ),
            ),
            e.let(
                "__n",
                _n(
                    e,
                    L,
                    arg("scope"),
                    e.cat(e.s("param__"), arg("name")),
                    False,
                    kind(e, L, "param", p("name", arg("name"))),
                    True,
                ),
            ),
            e.let(
                "__p",
                _port(
                    e,
                    L,
                    e.v("__n"),
                    "output",
                    False,
                    _any(e, L),
                    _data(e, L, arg("type")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            e.push(arg("scope", "params"), L.mk("param", p("name", arg("name")), p("port", e.v("__p")))),
            e.ret(e.v("__p")),
        ),
    )

    # --- fixed ranges ---
    range_t = L.T("range")
    L.func(
        top,
        "make_range",
        rec_t(p("node", node_t), p("cursor", L.int_t()), p("msb", L.bool_t())),
        range_t,
        e.seq(
            e.ret(
                L.mk(
                    "range",
                    p("node", arg("node")),
                    p("cursor", L.new_list(L.int_t(), arg("cursor"))),
                    p("msb", arg("msb")),
                )
            )
        ),
    )
    L.func(
        top,
        "fixed_range",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("bytes", L.int_t())),
        range_t,
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "fixed_range", p("len", arg("bytes"))))),
            e.ret(L.call("make_range", e.rec(p("node", e.v("__n")), p("cursor", e.int_of(0)), p("msb", L.false())))),
        ),
    )
    # sub_port({range, start, bytes, bits}): a port onto the range's bits from `start` (bits from the range's
    # start), `bytes` bytes and `bits` bits long: a fixed byte array when byte-aligned whole bytes, else a bit field
    seg_len = e.fld(e.v("__fr"), "len")
    L.func(
        top,
        "sub_port",
        rec_t(p("range", range_t), p("start", L.int_t()), p("bytes", L.int_t()), p("bits", L.int_t())),
        port_t,
        e.seq(
            e.let("__node", arg("range", "node")),
            e.let(
                "__fr",
                e.match_of(
                    e.fld(e.v("__node"), "kind"), "__k", L.panic(e.s("not a fixed range")), p("fixed_range", e.v("__k"))
                ),
            ),
            e.let("__len", e.mb.operator_add(e.mb.operator_mul(arg("bytes"), e.int_of(8)), arg("bits"))),
            e.let("__sb", e.mb.operator_div(arg("start"), e.int_of(8))),
            e.let("__si", e.mb.operator_mod(arg("start"), e.int_of(8))),
            e.if_only(
                e.mb.operator_gt(
                    e.mb.operator_add(arg("start"), e.v("__len")), e.mb.operator_mul(seg_len, e.int_of(8))
                ),
                L.panic(
                    e.s("range "),
                    e.fld(e.v("__node"), "id"),
                    e.s(" is "),
                    e.to_str(seg_len),
                    e.s(" bytes but a sub-range extends to bit "),
                    e.to_str(e.mb.operator_add(arg("start"), e.v("__len"))),
                ),
            ),
            e.if_only(
                e.eq(e.v("__len"), e.int_of(0)),
                L.panic(e.s("sub-range of "), e.fld(e.v("__node"), "id"), e.s(" is empty")),
            ),
            e.let(
                "__name",
                e.cat(
                    e.s("b"),
                    e.to_str(e.v("__sb")),
                    e.s("_"),
                    e.to_str(e.v("__si")),
                    e.s("_l"),
                    e.to_str(arg("bytes")),
                    e.s("_"),
                    e.to_str(arg("bits")),
                ),
            ),
            e.let(
                "__p",
                e.if_else(
                    L.and_(e.eq(arg("bits"), e.int_of(0)), e.eq(e.v("__si"), e.int_of(0))),
                    L.block(
                        "__b1",
                        e.let("__t", ptype(e, L, "bytes", p("n", arg("bytes")))),
                        _port(
                            e,
                            L,
                            e.v("__node"),
                            e.v("__name"),
                            False,
                            cons(e, L, "exact", p("t", e.v("__t"))),
                            e.v("__t"),
                            store(
                                e,
                                L,
                                "slice",
                                p("seg", e.v("__node")),
                                p("seg_len", seg_len),
                                p("start", e.v("__sb")),
                                p("len", arg("bytes")),
                            ),
                        ),
                    ),
                    L.block(
                        "__b2",
                        e.if_only(
                            e.mb.operator_gt(e.v("__len"), e.int_of(64)),
                            L.panic(
                                e.s("bit field of "),
                                e.fld(e.v("__node"), "id"),
                                e.s(" is "),
                                e.to_str(e.v("__len")),
                                e.s(" bits but at most 64 are supported"),
                            ),
                        ),
                        e.let("__t", ptype(e, L, "bits", p("n", e.v("__len")))),
                        _port(
                            e,
                            L,
                            e.v("__node"),
                            e.v("__name"),
                            False,
                            cons(e, L, "exact", p("t", e.v("__t"))),
                            e.v("__t"),
                            store(
                                e,
                                L,
                                "bits",
                                p("seg", e.v("__node")),
                                p("start_bit", arg("start")),
                                p("bits", e.v("__len")),
                                p("msb", arg("range", "msb")),
                            ),
                        ),
                    ),
                ),
            ),
            e.push(
                e.fld(e.v("__node"), "subs"),
                L.mk("sub", p("start", arg("start")), p("len", e.v("__len")), p("port", e.v("__p"))),
            ),
            e.ret(e.v("__p")),
        ),
    )
    L.func(
        top,
        "range_port",
        range_t,
        port_t,
        e.seq(
            e.let(
                "__len",
                e.match_of(
                    e.fld(e.v("arg"), "node", "kind"),
                    "__k",
                    L.panic(e.s("not a fixed range")),
                    p("fixed_range", e.fld(e.v("__k"), "len")),
                ),
            ),
            e.ret(
                L.call(
                    "sub_port",
                    e.rec(
                        p(
                            "range",
                            L.call(
                                "make_range",
                                e.rec(
                                    p("node", e.fld(e.v("arg"), "node")), p("cursor", e.int_of(0)), p("msb", L.false())
                                ),
                            ),
                        ),
                        p("start", e.int_of(0)),
                        p("bytes", e.v("__len")),
                        p("bits", e.int_of(0)),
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
        e.seq(
            e.ret(
                L.call(
                    "make_range",
                    e.rec(
                        p("node", e.fld(e.v("arg"), "node")),
                        p("cursor", L.first(e.fld(e.v("arg"), "cursor"))),
                        p("msb", L.true()),
                    ),
                )
            )
        ),
    )
    L.func(
        top,
        "range_sub",
        rec_t(p("range", range_t), p("bytes", L.int_t()), p("bits", L.int_t())),
        port_t,
        e.seq(
            e.let("__start", L.first(arg("range", "cursor"))),
            e.let(
                "__p",
                L.call(
                    "sub_port",
                    e.rec(
                        p("range", arg("range")),
                        p("start", e.v("__start")),
                        p("bytes", arg("bytes")),
                        p("bits", arg("bits")),
                    ),
                ),
            ),
            L.set_at(
                arg("range", "cursor"),
                e.int_of(0),
                e.mb.operator_add(
                    e.v("__start"), e.mb.operator_add(e.mb.operator_mul(arg("bytes"), e.int_of(8)), arg("bits"))
                ),
            ),
            e.ret(e.v("__p")),
        ),
    )
    L.func(
        top,
        "range_sub_at",
        rec_t(
            p("range", range_t),
            p("start_bytes", L.int_t()),
            p("start_bits", L.int_t()),
            p("bytes", L.int_t()),
            p("bits", L.int_t()),
        ),
        port_t,
        e.seq(
            e.ret(
                L.call(
                    "sub_port",
                    e.rec(
                        p("range", arg("range")),
                        p(
                            "start",
                            e.mb.operator_add(e.mb.operator_mul(arg("start_bytes"), e.int_of(8)), arg("start_bits")),
                        ),
                        p("bytes", arg("bytes")),
                        p("bits", arg("bits")),
                    ),
                )
            )
        ),
    )

    # --- other serial nodes ---
    L.func(
        top,
        "align",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("shift", L.int_t()), p("alignment", L.int_t())),
        None,
        e.seq(
            e.if_only(e.mb.operator_lt(arg("alignment"), e.int_of(1)), L.panic(e.s("alignment must be at least 1"))),
            _n(
                e,
                L,
                arg("scope"),
                arg("id"),
                True,
                kind(e, L, "align", p("shift", arg("shift")), p("alignment", arg("alignment"))),
            ),
        ),
    )

    def bytes_out(node):
        return _port(e, L, node, "output", False, _any(e, L), _data(e, L, ref_of(e, L, "bytes")))

    L.func(
        top,
        "dynamic_bytes",
        sid,
        rec_t(p("len", port_t), p("output", port_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "dynamic_bytes"))),
            e.let("__len", _port(e, L, e.v("__n"), "len", True, cons(e, L, "any_int"), derived=True)),
            ret(p("len", e.v("__len")), p("output", bytes_out(e.v("__n")))),
        ),
    )
    L.func(
        top,
        "delimited_bytes",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("delimiter", L.ubytes_t())),
        rec_t(p("output", port_t)),
        e.seq(
            e.if_only(L.empty(arg("delimiter")), L.panic(e.s("delimiter for "), arg("id"), e.s(" must not be empty"))),
            e.let(
                "__n",
                _n(
                    e, L, arg("scope"), arg("id"), True, kind(e, L, "delimited_bytes", p("delimiter", arg("delimiter")))
                ),
            ),
            ret(p("output", bytes_out(e.v("__n")))),
        ),
    )
    L.func(
        top,
        "remaining_bytes",
        sid,
        rec_t(p("output", port_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "remaining_bytes"))),
            ret(p("output", bytes_out(e.v("__n")))),
        ),
    )
    L.func(
        top,
        "varint",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("zigzag", L.bool_t())),
        rec_t(p("output", port_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "varint", p("zigzag", arg("zigzag"))))),
            ret(
                p(
                    "output",
                    _port(
                        e,
                        L,
                        e.v("__n"),
                        "output",
                        False,
                        _any(e, L),
                        _data(e, L, ref_of(e, L, "int", e.rec(p("signed", arg("zigzag")), p("bits", e.int_of(64))))),
                    ),
                )
            ),
        ),
    )
    # element_scope((scope, id)): a nesting node's element scope, before the node (`add_element` attaches it)
    L.func(
        top,
        "element_scope",
        e.tup(scope_t, L.str_t()),
        scope_t,
        e.seq(
            e.ret(
                L.call(
                    "new_scope",
                    e.fld(L.argn(0), "schema"),
                    e.cat(L.argn(1), e.s("__scope")),
                    L.none(L.rt("config")),
                    e.fld(L.argn(0), "seq"),
                )
            )
        ),
    )
    # add_element({node, element, escapable, isolated, take}): the element scope nested in the node's scope
    L.func(
        top,
        "add_element",
        rec_t(
            p("node", node_t),
            p("element", scope_t),
            p("escapable", L.bool_t()),
            p("isolated", L.bool_t()),
            p("take", L.bool_t()),
        ),
        None,
        e.seq(
            e.push(
                arg("element", "parent"),
                L.mk(
                    "parent",
                    p("scope", arg("node", "scope")),
                    p("node", arg("node")),
                    p("escapable", arg("escapable")),
                    p("isolated", arg("isolated")),
                ),
            ),
            e.push(arg("node", "element"), arg("element")),
            e.if_only(arg("take"), L.call("take_id", arg("node", "scope"), arg("element", "id"))),
        ),
    )

    def attach(escapable, isolated, take):
        return L.call(
            "add_element",
            e.rec(
                p("node", e.v("__n")),
                p("element", e.v("__el")),
                p("escapable", L.true() if escapable else L.false()),
                p("isolated", L.true() if isolated else L.false()),
                p("take", L.true() if take else L.false()),
            ),
        )

    output_port = lambda: _port(e, L, e.v("__n"), "output", False, _any(e, L))  # noqa: E731
    for name, mode, extra_arg in [
        ("dynamic_array", 0, None),
        ("fixed_array", 1, ("count", L.int_t())),
        ("remaining_array", 2, None),
        ("array_until", 3, None),
    ]:
        arg_fields = [p("scope", scope_t), p("id", L.str_t())] + ([p(*extra_arg)] if extra_arg else [])
        ret_fields = [p("node", node_t)]
        if mode == 0:
            ret_fields.append(p("len", port_t))
        ret_fields += [p("output", port_t), p("element", scope_t)]
        if mode == 3:
            ret_fields.append(p("stop", port_t))
        stmts = [e.let("__el", L.call("element_scope", arg("scope"), arg("id")))]
        if mode == 3:
            stmts += [
                e.let("__sn", _n(e, L, e.v("__el"), e.cat(arg("id"), e.s("__stop")), False, kind(e, L, "stop"), True)),
                e.let(
                    "__stop",
                    _port(
                        e,
                        L,
                        e.v("__sn"),
                        "stop",
                        True,
                        cons(e, L, "exact", p("t", _data(e, L, ref_of(e, L, "bool")))),
                        role=ROLE_READER,
                    ),
                ),
            ]
        count = arg("count") if mode == 1 else e.int_of(0)
        stmts += [
            e.let(
                "__n",
                _n(
                    e,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(e, L, "array", p("mode", e.int_of(mode)), p("count", count)),
                ),
            ),
            attach(False, False, False),
        ]
        rets = [p("node", e.v("__n"))]
        if mode == 0:
            stmts.append(e.let("__len", _port(e, L, e.v("__n"), "len", True, cons(e, L, "any_int"), derived=True)))
            rets.append(p("len", e.v("__len")))
        stmts.append(e.let("__out", output_port()))
        rets += [p("output", e.v("__out")), p("element", e.v("__el"))]
        if mode == 3:
            rets.append(p("stop", e.v("__stop")))
        L.func(top, name, rec_t(*arg_fields), rec_t(*ret_fields), e.seq(*stmts, ret(*rets)))
    L.func(
        top,
        "captured",
        sid,
        rec_t(p("bytes", port_t), p("output", port_t), p("element", scope_t)),
        e.seq(
            e.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "captured"))),
            attach(True, False, True),
            e.let(
                "__b",
                _port(
                    e,
                    L,
                    e.v("__n"),
                    "bytes",
                    False,
                    _any(e, L),
                    _data(e, L, ref_of(e, L, "bytes")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            e.let("__out", output_port()),
            ret(p("bytes", e.v("__b")), p("output", e.v("__out")), p("element", e.v("__el"))),
        ),
    )
    for name, end in [("at", False), ("at_end", True)]:
        L.func(
            top,
            name,
            sid,
            rec_t(p("pos", port_t), p("output", port_t), p("element", scope_t)),
            e.seq(
                e.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
                e.let(
                    "__n",
                    _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "at", p("end", L.true() if end else L.false()))),
                ),
                attach(True, False, True),
                e.let("__pos", _port(e, L, e.v("__n"), "pos", True, cons(e, L, "any_int"), role=ROLE_READER)),
                e.let("__out", output_port()),
                ret(p("pos", e.v("__pos")), p("output", e.v("__out")), p("element", e.v("__el"))),
            ),
        )
    L.func(
        top,
        "scan_back",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("signature", L.ubytes_t()), p("max_distance", L.long_t())),
        rec_t(p("output", port_t), p("element", scope_t)),
        e.seq(
            e.if_only(L.empty(arg("signature")), L.panic(e.s("scan_back "), arg("id"), e.s(" has an empty signature"))),
            e.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            e.let(
                "__n",
                _n(
                    e,
                    L,
                    arg("scope"),
                    arg("id"),
                    True,
                    kind(e, L, "scan_back", p("signature", arg("signature")), p("max_distance", arg("max_distance"))),
                ),
            ),
            attach(True, True, True),
            e.let("__out", output_port()),
            ret(p("output", e.v("__out")), p("element", e.v("__el"))),
        ),
    )
    L.func(
        top,
        "option",
        sid,
        rec_t(p("present", port_t), p("output", port_t), p("element", scope_t)),
        e.seq(
            e.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "option"))),
            attach(True, False, True),
            e.let(
                "__pr",
                _port(
                    e,
                    L,
                    e.v("__n"),
                    "present",
                    True,
                    cons(e, L, "exact", p("t", _data(e, L, ref_of(e, L, "bool")))),
                    derived=True,
                ),
            ),
            e.let("__out", output_port()),
            ret(p("present", e.v("__pr")), p("output", e.v("__out")), p("element", e.v("__el"))),
        ),
    )
    L.func(
        top,
        "sized",
        sid,
        rec_t(p("len", port_t), p("output", port_t), p("element", scope_t)),
        e.seq(
            e.let("__el", L.call("element_scope", arg("scope"), arg("id"))),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "sized"))),
            attach(True, True, True),
            e.let("__len", _port(e, L, e.v("__n"), "len", True, cons(e, L, "any_int"), derived=True)),
            e.let("__out", output_port()),
            ret(p("len", e.v("__len")), p("output", e.v("__out")), p("element", e.v("__el"))),
        ),
    )

    # --- enums ---
    L.func(
        top,
        "enum_",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("type", handle_t)),
        rec_t(p("node", node_t), p("tag", port_t), p("output", port_t)),
        e.seq(
            e.match_of(
                e.call_m0(arg("type"), "kind"),
                "__hk",
                L.panic(
                    e.s("enum "), arg("id"), e.s(": the type "), e.call_m0(arg("type"), "name"), e.s(" is not a union")
                ),
                p("union", e.seq()),
            ),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "enum_", p("type", arg("type"))))),
            e.let("__tag", _port(e, L, e.v("__n"), "tag", True, _any(e, L), derived=True)),
            e.let(
                "__out",
                _port(e, L, e.v("__n"), "output", False, _any(e, L), _data(e, L, ref_of(e, L, "named", arg("type")))),
            ),
            ret(p("node", e.v("__n")), p("tag", e.v("__tag")), p("output", e.v("__out"))),
        ),
    )
    enum_type = e.match_of(
        L.arg("enum_", "kind"), "__ek", L.panic(e.s("not an enum node")), p("enum_", e.fld(e.v("__ek"), "type"))
    )
    # check_variant((enum node, variant handle)): the variant is the enum type's and not taken yet
    L.func(
        top,
        "check_variant",
        e.tup(node_t, e.fld(e.v("tm"), "variant", "type")),
        None,
        e.seq(
            e.let(
                "__h",
                e.match_of(
                    e.fld(L.argn(0), "kind"),
                    "__ek",
                    L.panic(e.s("not an enum node")),
                    p("enum_", e.fld(e.v("__ek"), "type")),
                ),
            ),
            *L.any_(
                "__of",
                e.call_m0(e.v("__h"), "variants"),
                "__v",
                e.eq(e.call_m0(e.v("__v"), "id"), e.call_m0(L.argn(1), "id")),
            ),
            e.if_only(
                e.not_(e.fld(e.v("__of"), "v")),
                L.panic(
                    e.s("the variant "),
                    e.call_m0(L.argn(1), "name"),
                    e.s(" is not of the union "),
                    e.call_m0(e.v("__h"), "name"),
                ),
            ),
            *L.any_(
                "__dup",
                e.fld(L.argn(0), "variants"),
                "__v",
                e.eq(e.call_m0(e.fld(e.v("__v"), "variant"), "id"), e.call_m0(L.argn(1), "id")),
            ),
            e.foreach(
                e.fld(L.argn(0), "default"),
                "__d",
                e.if_only(
                    e.eq(e.call_m0(e.fld(e.v("__d"), "variant"), "id"), e.call_m0(L.argn(1), "id")),
                    e.mb.set(e.fld(e.v("__dup"), "v"), L.true()),
                ),
            ),
            e.if_only(
                e.fld(e.v("__dup"), "v"),
                L.panic(
                    e.s("enum "),
                    e.fld(L.argn(0), "id"),
                    e.s(" already has a variant named "),
                    e.call_m0(L.argn(1), "name"),
                ),
            ),
        ),
    )
    del enum_type
    variant_t = e.fld(e.v("tm"), "variant", "type")
    L.func(
        top,
        "variant",
        rec_t(p("enum_", node_t), p("id", L.str_t()), p("variant", variant_t), p("tag", L.UT("constv"))),
        scope_t,
        e.seq(
            L.call("check_variant", arg("enum_"), arg("variant")),
            e.let(
                "__s",
                L.call(
                    "sub_scope",
                    e.rec(
                        p("scope", arg("enum_", "scope")),
                        p("id", arg("id")),
                        p("node", arg("enum_")),
                        p("escapable", L.true()),
                        p("isolated", L.false()),
                        p("take", L.true()),
                    ),
                ),
            ),
            e.push(
                arg("enum_", "variants"),
                L.mk(
                    "variant",
                    p("variant", arg("variant")),
                    p("tag", arg("tag")),
                    p("element", L.new_list(L.rt("scope"), e.v("__s"))),
                ),
            ),
            e.ret(e.v("__s")),
        ),
    )
    L.func(
        top,
        "variant_unit",
        rec_t(p("enum_", node_t), p("variant", variant_t), p("tag", L.UT("constv"))),
        None,
        e.seq(
            L.call("check_variant", arg("enum_"), arg("variant")),
            e.push(
                arg("enum_", "variants"),
                L.mk(
                    "variant",
                    p("variant", arg("variant")),
                    p("tag", arg("tag")),
                    p("element", L.new_list(L.rt("scope"))),
                ),
            ),
        ),
    )
    L.func(
        top,
        "default",
        rec_t(p("enum_", node_t), p("id", L.str_t()), p("variant", variant_t)),
        rec_t(p("scope", scope_t), p("tag", port_t)),
        e.seq(
            L.call("check_variant", arg("enum_"), arg("variant")),
            e.if_only(
                L.nonempty(arg("enum_", "default")),
                L.panic(e.s("default variant already set for enum "), arg("enum_", "id")),
            ),
            e.let("__tt", L.call("port_type", L.call("port_named", arg("enum_"), e.s("tag")))),
            e.if_only(
                L.empty(e.v("__tt")),
                L.panic(
                    e.s("connect the tag of enum "), arg("enum_", "id"), e.s(" before defining the default variant")
                ),
            ),
            e.let(
                "__s",
                L.call(
                    "sub_scope",
                    e.rec(
                        p("scope", arg("enum_", "scope")),
                        p("id", arg("id")),
                        p("node", arg("enum_")),
                        p("escapable", L.true()),
                        p("isolated", L.false()),
                        p("take", L.true()),
                    ),
                ),
            ),
            e.let("__d", _n(e, L, e.v("__s"), e.cat(arg("id"), e.s("__tag")), False, kind(e, L, "enum_tag"), True)),
            e.let("__t", _port(e, L, e.v("__d"), "output", False, _any(e, L), L.first(e.v("__tt")))),
            e.push(
                arg("enum_", "default"),
                L.mk("default", p("variant", arg("variant")), p("dummy", e.v("__d")), p("element", e.v("__s"))),
            ),
            ret(p("scope", e.v("__s")), p("tag", e.v("__t"))),
        ),
    )

    # --- procedures ---
    L.func(
        top,
        "call",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("procedure", scope_t)),
        rec_t(p("node", node_t), p("output", port_t)),
        e.seq(
            e.if_only(
                e.not_(arg("procedure", "procedure")),
                L.panic(
                    e.s("call "),
                    arg("id"),
                    e.s(" targets scope "),
                    arg("procedure", "id"),
                    e.s(" which isn't a procedure"),
                ),
            ),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), True, kind(e, L, "call", p("procedure", arg("procedure"))))),
            ret(p("node", e.v("__n")), p("output", output_port())),
        ),
    )
    L.func(
        top,
        "call_param",
        rec_t(p("call", node_t), p("name", L.str_t())),
        port_t,
        e.seq(
            e.let(
                "__proc",
                e.match_of(
                    arg("call", "kind"),
                    "__ck",
                    L.panic(e.s("not a call node")),
                    p("call", e.fld(e.v("__ck"), "procedure")),
                ),
            ),
            e.let("__pp", e.rec(p("v", L.new_list(L.rt("port"))))),
            e.foreach(
                e.fld(e.v("__proc"), "params"),
                "__x",
                e.if_only(
                    e.eq(e.fld(e.v("__x"), "name"), arg("name")),
                    e.push(e.fld(e.v("__pp"), "v"), e.fld(e.v("__x"), "port")),
                ),
            ),
            e.if_only(
                L.empty(e.fld(e.v("__pp"), "v")),
                L.panic(e.s("procedure "), e.fld(e.v("__proc"), "id"), e.s(" has no parameter "), arg("name")),
            ),
            e.foreach(
                arg("call", "ports"),
                "__x",
                e.if_only(
                    e.eq(e.fld(e.v("__x"), "name"), arg("name")),
                    L.panic(
                        e.s("call "), arg("call", "id"), e.s(" already has parameter "), arg("name"), e.s(" connected")
                    ),
                ),
            ),
            e.ret(
                _port(
                    e,
                    L,
                    arg("call"),
                    arg("name"),
                    True,
                    cons(e, L, "exact", p("t", L.call("resolved_type", L.first(e.fld(e.v("__pp"), "v"))))),
                    role=ROLE_READER,
                )
            ),
        ),
    )

    # --- custom nodes ---
    value_t = e.mb.eval_value()
    for name, kind_tag, serial in [("serial_custom", "serial_custom", True), ("custom", "custom", False)]:
        L.func(
            top,
            name,
            rec_t(p("scope", scope_t), p("id", L.str_t()), p("type", ref_t), p("read", value_t), p("write", value_t)),
            rec_t(p("node", node_t), p("output", port_t)),
            e.seq(
                e.let(
                    "__n",
                    _n(
                        e,
                        L,
                        arg("scope"),
                        arg("id"),
                        serial,
                        kind(e, L, kind_tag, p("read", arg("read")), p("write", arg("write"))),
                    ),
                ),
                ret(
                    p("node", e.v("__n")),
                    p("output", _port(e, L, e.v("__n"), "output", False, _any(e, L), _data(e, L, arg("type")))),
                ),
            ),
        )
    L.func(
        top,
        "derive",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("type", ref_t), p("code", value_t)),
        rec_t(p("node", node_t), p("output", port_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "derive", p("code", arg("code"))))),
            ret(
                p("node", e.v("__n")),
                p(
                    "output",
                    _port(
                        e,
                        L,
                        e.v("__n"),
                        "output",
                        False,
                        _any(e, L),
                        _data(e, L, arg("type")),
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
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("code", value_t)),
        rec_t(p("node", node_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "check", p("code", arg("code"))))),
            ret(p("node", e.v("__n"))),
        ),
    )
    L.func(
        top,
        "computed",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("check", value_t), p("compute", value_t)),
        rec_t(p("node", node_t)),
        e.seq(
            e.let(
                "__n",
                _n(
                    e,
                    L,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(e, L, "computed", p("check", arg("check")), p("compute", arg("compute"))),
                ),
            ),
            ret(p("node", e.v("__n"))),
        ),
    )
    # input/input_typed/context({node, name[, type]}): a new input port of a custom, serial custom, derive, check or
    # computed node (passed to its functions in creation order); a derive's and a check's inputs are context
    # inputs, a computed node's are derived
    unique_name = e.foreach(
        arg("node", "ports"),
        "__x",
        e.if_only(
            e.eq(e.fld(e.v("__x"), "name"), arg("name")),
            L.panic(e.s("custom node "), arg("node", "id"), e.s(" already has a port named "), arg("name")),
        ),
    )

    def input_port(cons_expr, context):
        role_ctx = e.int_of(ROLE_READER)
        role = e.match_of(
            arg("node", "kind"),
            "__ik",
            L.panic(e.s("node "), arg("node", "id"), e.s(" takes no inputs")),
            p("custom", role_ctx if context else e.int_of(ROLE_NONE)),
            p("serial_custom", role_ctx if context else e.int_of(ROLE_NONE)),
            p("computed", role_ctx if context else e.int_of(ROLE_NONE)),
            p("derive", role_ctx),
            p("check", role_ctx),
        )
        derived = e.match_of(arg("node", "kind"), "__ik", L.false(), p("computed", L.false() if context else L.true()))
        return e.seq(
            unique_name,
            e.ret(
                L.call(
                    "new_port",
                    e.rec(
                        p("node", arg("node")),
                        p("name", arg("name")),
                        p("input", L.true()),
                        p("cons", cons_expr),
                        p("type", L.new_list(L.ut("ptype"))),
                        p("store", store(e, L, "var")),
                        p("role", role),
                        p("derived", derived),
                    ),
                )
            ),
        )

    L.func(top, "input", rec_t(p("node", node_t), p("name", L.str_t())), port_t, input_port(_any(e, L), False))
    L.func(
        top,
        "input_typed",
        rec_t(p("node", node_t), p("name", L.str_t()), p("type", ref_t)),
        port_t,
        input_port(cons(e, L, "exact", p("t", _data(e, L, arg("type")))), False),
    )
    L.func(top, "context", rec_t(p("node", node_t), p("name", L.str_t())), port_t, input_port(_any(e, L), True))
    L.func(
        top,
        "assert_eq",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("a", port_t), p("b", port_t)),
        rec_t(p("node", node_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "assert_eq"))),
            e.let("__a", _port(e, L, e.v("__n"), "a", True, _any(e, L), role=ROLE_READER)),
            e.let("__b", _port(e, L, e.v("__n"), "b", True, _any(e, L), role=ROLE_READER)),
            L.call("connect", arg("a"), e.v("__a")),
            L.call("connect", arg("b"), e.v("__b")),
            ret(p("node", e.v("__n"))),
        ),
    )

    # --- transformation nodes ---
    L.func(
        top,
        "int",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("big", L.bool_t()), p("signed", L.bool_t())),
        rec_t(p("input", port_t), p("output", port_t)),
        e.seq(
            e.let(
                "__n",
                _n(
                    e,
                    L,
                    arg("scope"),
                    arg("id"),
                    False,
                    kind(e, L, "int", p("big", arg("big")), p("signed", arg("signed"))),
                ),
            ),
            e.let("__in", _port(e, L, e.v("__n"), "input", True, cons(e, L, "bytes_or_bits"))),
            e.let("__out", _port(e, L, e.v("__n"), "output", False, cons(e, L, "any_int"))),
            ret(p("input", e.v("__in")), p("output", e.v("__out"))),
        ),
    )
    serial_in = rec_t(p("scope", scope_t), p("id", L.str_t()), p("serial", port_t))
    for name, kind_tag, in_name, out_ref in [
        ("bool", "bool_", "int", lambda: ref_of(e, L, "bool")),
        ("string_utf8", "string_utf8", "bytes", lambda: ref_of(e, L, "string")),
    ]:
        L.func(
            top,
            name,
            serial_in,
            rec_t(p("output", port_t)),
            e.seq(
                e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, kind_tag))),
                e.let("__out", _port(e, L, e.v("__n"), "output", False, _any(e, L), _data(e, L, out_ref()))),
                e.let("__in", _port(e, L, e.v("__n"), in_name, True, _any(e, L))),
                L.call("connect", arg("serial"), e.v("__in")),
                ret(p("output", e.v("__out"))),
            ),
        )
    L.func(
        top,
        "float",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("serial", port_t), p("big", L.bool_t())),
        rec_t(p("output", port_t)),
        e.seq(
            e.let("__st", L.call("port_type", arg("serial"))),
            e.if_only(
                L.empty(e.v("__st")),
                L.panic(e.s("float input port "), L.call("port_full_name", arg("serial")), e.s(" has no type yet")),
            ),
            e.let(
                "__bits",
                e.match_of(
                    L.first(e.v("__st")),
                    "__t",
                    e.int_of(0),
                    p(
                        "bytes",
                        e.if_else(
                            e.eq(e.fld(e.v("__t"), "n"), e.int_of(4)),
                            e.int_of(32),
                            e.if_else(e.eq(e.fld(e.v("__t"), "n"), e.int_of(8)), e.int_of(64), e.int_of(0)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("__bits"), e.int_of(0)),
                L.panic(
                    e.s("unsupported float input type "),
                    L.call("ptype_text", L.first(e.v("__st"))),
                    e.s(", must be 4 or 8 bytes"),
                ),
            ),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "float_", p("big", arg("big"))))),
            e.let(
                "__out",
                _port(
                    e,
                    L,
                    e.v("__n"),
                    "output",
                    False,
                    _any(e, L),
                    _data(e, L, ref_of(e, L, "float", e.rec(p("bits", e.v("__bits"))))),
                ),
            ),
            e.let("__in", _port(e, L, e.v("__n"), "bytes", True, _any(e, L))),
            L.call("connect", arg("serial"), e.v("__in")),
            ret(p("output", e.v("__out"))),
        ),
    )
    L.func(
        top,
        "const_",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("serial", port_t), p("value", L.UT("constv"))),
        rec_t(p("node", node_t)),
        e.seq(
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "const_", p("value", arg("value"))))),
            e.let("__in", _port(e, L, e.v("__n"), "input", True, _any(e, L))),
            L.call("connect", arg("serial"), e.v("__in")),
            ret(p("node", e.v("__n"))),
        ),
    )
    L.func(
        top,
        "object",
        rec_t(p("scope", scope_t), p("id", L.str_t()), p("type", handle_t)),
        rec_t(p("node", node_t), p("output", port_t)),
        e.seq(
            e.match_of(
                e.call_m0(arg("type"), "kind"),
                "__hk",
                L.panic(
                    e.s("object "),
                    arg("id"),
                    e.s(": the type "),
                    e.call_m0(arg("type"), "name"),
                    e.s(" is not a struct"),
                ),
                p("struct", e.seq()),
            ),
            e.let("__n", _n(e, L, arg("scope"), arg("id"), False, kind(e, L, "object", p("type", arg("type"))))),
            e.let(
                "__out",
                _port(e, L, e.v("__n"), "output", False, _any(e, L), _data(e, L, ref_of(e, L, "named", arg("type")))),
            ),
            ret(p("node", e.v("__n")), p("output", e.v("__out"))),
        ),
    )
    field_t = e.fld(e.v("tm"), "field", "type")
    obj_type = e.match_of(
        arg("obj", "kind"), "__ok", L.panic(e.s("not an object node")), p("object", e.fld(e.v("__ok"), "type"))
    )
    L.func(
        top,
        "field",
        rec_t(p("obj", node_t), p("field", field_t)),
        port_t,
        e.seq(
            e.let("__h", obj_type),
            *L.any_(
                "__of",
                e.call_m0(e.v("__h"), "fields"),
                "__f",
                e.eq(e.call_m0(e.v("__f"), "id"), e.call_m0(arg("field"), "id")),
            ),
            e.if_only(
                e.not_(e.fld(e.v("__of"), "v")),
                L.panic(
                    e.s("the field "),
                    e.call_m0(arg("field"), "name"),
                    e.s(" is not of the struct "),
                    e.call_m0(e.v("__h"), "name"),
                ),
            ),
            e.foreach(
                arg("obj", "fields"),
                "__x",
                e.if_only(
                    e.eq(e.call_m0(e.fld(e.v("__x"), "field"), "id"), e.call_m0(arg("field"), "id")),
                    L.panic(
                        e.s("object "),
                        arg("obj", "id"),
                        e.s(" already has a field named "),
                        e.call_m0(arg("field"), "name"),
                    ),
                ),
            ),
            e.let(
                "__p",
                _port(
                    e,
                    L,
                    arg("obj"),
                    e.call_m0(arg("field"), "name"),
                    True,
                    _any(e, L),
                    _data(e, L, e.call_m0(arg("field"), "type")),
                ),
            ),
            e.push(arg("obj", "fields"), L.mk("objfield", p("field", arg("field")), p("port", e.v("__p")))),
            e.ret(e.v("__p")),
        ),
    )
    L.func(
        top,
        "root",
        rec_t(p("scope", scope_t), p("port", port_t)),
        None,
        e.seq(
            e.if_only(
                L.nonempty(arg("scope", "root")),
                L.panic(
                    e.s("a rust root has already been defined for this scope: "),
                    L.call("port_full_name", L.first(arg("scope", "root"))),
                ),
            ),
            e.let(
                "__n",
                _n(e, L, arg("scope"), e.cat(arg("scope", "id"), e.s("__rust_root")), False, kind(e, L, "root"), True),
            ),
            e.let("__in", _port(e, L, e.v("__n"), "input", True, _any(e, L))),
            L.call("connect", arg("port"), e.v("__in")),
            e.push(arg("scope", "root"), e.v("__in")),
        ),
    )
    # tag values (enum tags and const values): ints, bools, text, bytes
    for name, tag, t_ in [
        ("tag_int", "int", L.long_t()),
        ("tag_bool", "bool", L.bool_t()),
        ("tag_str", "str", L.str_t()),
    ]:
        L.func(top, name, t_, L.UT("constv"), e.seq(e.ret(L.uv("constv", tag, L.mk("cv_" + tag, p("v", e.v("arg")))))))
    L.func(
        top,
        "tag_bytes",
        L.ubytes_t(),
        L.UT("constv"),
        e.seq(e.ret(L.uv("constv", "bytes", L.mk("cv_bytes", p("v", e.v("arg")))))),
    )
