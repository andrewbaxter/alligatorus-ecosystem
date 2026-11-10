"""inarybay-dynamic.atz, part two: the codec, the per-scope states and the constant functions composing the code of
values and their assignment (see inarybay_dynamic.py for the module's description).

Generated code keeps one state per scope run: a declared record of the codec's set with an `offset` (reading: the
byte offset in the stream, carried into nested scopes and back; writing: the offset in the scope's own output),
a `start` (the scope's start offset, for alignment), the `parent` state (nested scopes; outer values are reached
through it), `fixups` (a stream root that seeks: regions placed after everything else) and an option field per
value: one per net the scope owns (keyed by the net's uid), one per serial node's segment (the node's uid), one
per custom-like node's write result (`r` + the node's uid, when it has several inputs).
"""

from ..eco_mb import p
from ..target_mb import (
    a,
    body,
    const_arg,
    const_eval_in,
    cv_no,
    cve_code,
    graft,
    loc,
    lt,
    must_v,
    ok_cve,
    ret_m,
    staged_in,
    t,
    tuple_elements,
    unwrap_m,
    xx,
)

SNIPPET = 2

CONST_FNS = [
    "gen_init",
    "gen_scope",
    "gen_val",
    "gen_assign",
    "gen_eq",
    "gen_read_node",
    "gen_write_node",
    "gen_stream_node",
    "gen_args",
    "gen_results",
    "gen_params",
    "gen_read_top",
    "gen_write_top",
    "gen_proc_read",
    "gen_proc_write",
    "read",
    "write",
]

# Host functions of the set (run at compile time by the constant functions and `build`).
HOST_FUNCTIONS = ["net_type", "chain", "proc_args_type", "proc_ret_type", "slot_key", "collect", "build"]


def up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def lo(e, name):
    return e.lower(e.v(name))


def key(e, expr):
    return e.mb.as_(expr, e.mb.types_constkey())


def lo_key(e, var):
    """A graph value (a host binding) lowered into a snippet as its uid key."""
    return e.lower(key(e, e.fld(e.v(var), "uid")))


def G(e, name, *args):
    """In a snippet: a call of the constant function `name` (its code spliced in)."""
    return e.call(up(e, e.fld(e.v(name + "_b"), "func")), e.tup(*args))


def RT(e, name, *args):
    """In a snippet: a call of the runtime function `name`."""
    if not args:
        return e.call(up(e, e.v(name)), e.tup())
    return e.call(up(e, e.v(name)), args[0] if len(args) == 1 else e.tup(*args))


def ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def S(e, expr):
    return staged_in(e, expr)


def seq_codes(e, list_expr):
    return cv_no(
        e,
        unwrap_m(
            e,
            e.pipe(
                e.fld(xx(e), "target"),
                e.fld(e.mb.eval_target(), "seq"),
                e.rec(p("loc", loc(e)), p("entries", list_expr)),
            ),
            e.mb.types_cve(),
        ),
    )


def push_code(e, list_name, cv):
    return e.push(e.v(list_name), cve_code(e, cv))


def ib(e, *path):
    return e.fld(e.v("ib"), *path)


def ib_call(e, name, *args):
    """A call of an inarybay.atz function from a host body (lowered once)."""
    f = e.lower(ib(e, name))
    if len(args) == 1:
        return e.call(f, args[0])
    return e.call(f, e.tup(*args))


def host_staged(e, expr):
    """`staged_in` for a host helper yielding a plain code value: compile errors leave by `compile_errors`."""
    return must_v(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def throw(e, L, code, detail, offset=None):
    """In a snippet: throws the codec's error (`offset` an int expression, none for a write error)."""
    off = (
        L.none(e.mb.types_int())
        if offset is None
        else e.call_m(e.call(e.mb.types_option(), e.mb.types_int()), "some", offset)
    )
    return e.mb.throw_(
        e.mb.as_(
            e.rec(p("code", e.dstr(code)), p("node", lo(e, "nid")), p("offset", off), p("detail", detail)),
            up(e, e.fld(e.v("err_r"), "type")),
        )
    )


def args(e, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` (name, spec) pairs; spec None takes
    the code value as it is, "scope"/"node"/"port" a graph value by its key (the codec bound first), else a
    `const_arg` spec."""
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", len(specs))
    for i, (name, spec) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(i))
        if spec is None:
            out.append(e.let(name, cv))
        elif spec in ("scope", "node", "port"):
            out += const_arg(e, label, cv, "key", name + "_key", name)
            out.append(e.let(name, e.call_m(e.v("codec"), spec + "_by", e.v(name + "_key"))))
        else:
            out += const_arg(e, label, cv, spec, name, name)
    return out


def codec_spec(e):
    return ("obj", lt(e, "codec"))


def cf_impl(e, top, name, body_):
    top.append(
        e.call_m(
            e.v(name + "_b"),
            "impl",
            e.rec(
                p("impl_body", e.stage(body_)),
                p("exception_type", e.mb.opt_none_type()),
                p("description", e.opt_none(e.mb.types_string())),
            ),
        )
    )


def codec_object(e, L, top):
    """The codec: the schema, the graph, the state types and slots per scope, the graph values by key and the
    generated functions."""
    ck = e.mb.types_constkey()
    value_map_t = e.map_type(ck, e.mb.eval_value())
    type_map_t = e.map_type(ck, e.mb.eval_type())
    T = lambda n: ib(e, "types", n)  # noqa: E731
    fields = [
        ("schema", T("schema")),
        ("graph", e.fld(e.v("tmd"), "graph", "type")),
        ("states", type_map_t),
        ("slots", e.map_type(ck, e.list_type(e.fld(e.v("slot_r"), "type")))),
        ("nets", e.map_type(ck, T("net"))),
        ("scopes", e.map_type(ck, T("scope"))),
        ("nodes", e.map_type(ck, T("node"))),
        ("ports", e.map_type(ck, T("port"))),
        ("readers", value_map_t),
        ("writers", value_map_t),
        ("preads", value_map_t),
        ("pwrites", value_map_t),
    ]
    top.append(e.let("codec", e.def_object(e.v("d"), "inarybay codec")))
    top.append(e.object_impl(e.v("codec"), e.rec(*[p(n, t_) for n, t_ in fields])))
    inner = lambda *xs: e.fld(e.v("inner"), *xs)  # noqa: E731

    def method(name, arg_t, ret, body_):
        top.append(e.method_impl(e.v("codec"), name, arg_t, e.option_type_some(ret), e.stage(body_)))

    for n, t_ in fields:
        method(n, e.tup(), t_, e.seq(e.ret(inner(n))))

    def lookup(map_name, k, what):
        return e.seq(
            e.let("__k", key(e, k)),
            e.if_only(
                e.not_(e.call_m(inner(map_name), "has", e.v("__k"))), L.panic(e.s(what + " is not of this codec"))
            ),
            e.ret(e.call_m(inner(map_name), "get", e.v("__k"))),
        )

    for name, map_name, t_ in [
        ("scope_by", "scopes", T("scope")),
        ("node_by", "nodes", T("node")),
        ("port_by", "ports", T("port")),
    ]:
        method(name, ck, t_, lookup(map_name, e.v("arg"), "the " + name[:-3]))
    method("state", T("scope"), e.mb.eval_type(), lookup("states", e.fld(e.v("arg"), "uid"), "the scope"))
    method("net_by", ck, T("net"), lookup("nets", e.v("arg"), "the net"))
    method(
        "slots_list",
        T("scope"),
        e.list_type(e.fld(e.v("slot_r"), "type")),
        lookup("slots", e.fld(e.v("arg"), "uid"), "the scope"),
    )
    # slot_type((scope, key)): the type of a scope's slot
    method(
        "slot_type",
        e.tup(T("scope"), ck),
        e.mb.eval_type(),
        e.mb.labeled(
            "m",
            e.seq(
                e.foreach(
                    e.call_m(inner("slots"), "get", key(e, e.fld(L.argn(0), "uid"))),
                    "__sl",
                    e.if_only(
                        e.eq(e.fld(e.v("__sl"), "key"), L.argn(1)), e.mb.return_to("m", e.fld(e.v("__sl"), "type"))
                    ),
                ),
                L.panic(e.s("no such slot")),
            ),
        ),
    )
    method("reader", L.str_t(), e.mb.eval_value(), lookup("readers", e.v("arg"), "the prefix"))
    method("writer", L.str_t(), e.mb.eval_value(), lookup("writers", e.v("arg"), "the prefix"))
    method("pread", T("scope"), e.mb.eval_value(), lookup("preads", e.fld(e.v("arg"), "uid"), "the procedure"))
    method("pwrite", T("scope"), e.mb.eval_value(), lookup("pwrites", e.fld(e.v("arg"), "uid"), "the procedure"))


def host(e, L, top):
    """Host helpers: a net's value type, the state chain from a scope to an ancestor, a slot's key."""
    T = lambda n: ib(e, "types", n)  # noqa: E731
    g = e.call_m0(L.argn(0), "graph")
    type_of = lambda ref: e.call_m(g, "type_of", ref)  # noqa: E731
    # net_type((codec, net)): the type of the net's value: fixed bytes a byte list, a bit field the unsigned int
    # carrying it, data its ref's type
    L.func(
        top,
        "net_type",
        e.tup(t(e, "codec"), T("net")),
        e.mb.eval_type(),
        e.seq(
            e.let("__t", L.first(e.fld(L.argn(1), "type"))),
            e.ret(type_of(ib_call(e, "ptype_ref", e.v("__t")))),
        ),
    )
    # slot_key((kind, uid)): a state field's key: "n" a net, "s" a segment, "r" a write result, + the uid
    L.func(
        top,
        "slot_key",
        e.tup(L.str_t(), L.unique_t()),
        e.mb.types_constkey(),
        e.seq(e.ret(key(e, e.cat(L.argn(0), e.call(e.eval_builtin("constkey_canonical"), key(e, L.argn(1))))))),
    )
    # chain({xx, loc, from, to, st}): the cve of the state of `to` (an ancestor of `from`, or `from`), reached from
    # `from`'s state `st` through `parent`
    cve_t = e.mb.types_cve()
    arg = L.arg
    L.func(
        top,
        "chain",
        e.rec(
            p("xx", e.mb.builtin("types", "expr_context")),
            p("loc", e.mb.builtin("types", "qexpr_id")),
            p("from", T("scope")),
            p("to", T("scope")),
            p("st", cve_t),
        ),
        cve_t,
        e.seq(
            e.let("__cvs", L.new_list(cve_t, arg("st"))),
            e.let("__at", e.rec(p("s", arg("from")))),
            L.while_(
                "__up",
                e.not_(L.same(e.fld(e.v("__at"), "s"), arg("to"))),
                e.if_only(
                    L.empty(e.fld(e.v("__at"), "s", "parent")),
                    L.panic(e.s("the scope "), arg("to", "id"), e.s(" is not around "), arg("from", "id")),
                ),
                L.set_at(
                    e.v("__cvs"),
                    e.int_of(0),
                    host_staged(
                        e,
                        e.call_m(e.mb.field(graft(e, L.first(e.v("__cvs"))), e.s("parent")), "get", e.int_of(0)),
                    ),
                ),
                e.mb.set(e.fld(e.v("__at"), "s"), e.fld(L.first(e.fld(e.v("__at"), "s", "parent")), "scope")),
            ),
            e.ret(L.first(e.v("__cvs"))),
        ),
    )
    # proc_args_type((codec, procedure, read)): a procedure function's argument type: {reader, offset} (or
    # {writer, value}) and a field per parameter
    rmap = e.map_new(e.mb.types_constkey(), e.mb.eval_type())
    L.func(
        top,
        "proc_args_type",
        e.tup(t(e, "codec"), T("scope"), L.bool_t()),
        e.mb.eval_type(),
        e.seq(
            e.let("__m", rmap),
            e.if_else(
                L.argn(2),
                e.seq(
                    e.call_m(
                        e.v("__m"), "put", e.tup(key(e, e.s("reader")), e.mb.as_(lt(e, "reader"), e.mb.eval_type()))
                    ),
                    e.call_m(e.v("__m"), "put", e.tup(key(e, e.s("offset")), e.mb.as_(L.int_t(), e.mb.eval_type()))),
                ),
                e.seq(
                    e.call_m(
                        e.v("__m"), "put", e.tup(key(e, e.s("writer")), e.mb.as_(lt(e, "writer"), e.mb.eval_type()))
                    ),
                    e.call_m(
                        e.v("__m"),
                        "put",
                        e.tup(
                            key(e, e.s("value")),
                            L.call("net_type", L.argn(0), ib_call(e, "net_of", ib_call(e, "root_port", L.argn(1)))),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(L.argn(1), "params"),
                "__pp",
                e.call_m(
                    e.v("__m"),
                    "put",
                    e.tup(
                        key(e, e.fld(e.v("__pp"), "name")),
                        L.call("net_type", L.argn(0), ib_call(e, "net_of", e.fld(e.v("__pp"), "port"))),
                    ),
                ),
            ),
            e.ret(e.call(e.mb.builtin("types", "record"), e.v("__m"))),
        ),
    )


def _state_of(e, L, from_var, to_expr, st_var):
    """Host: the cve of the state of the scope `to_expr` from the scope bound as `from_var` with state cve
    `st_var`."""
    return L.call(
        "chain",
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("from", e.v(from_var)), p("to", to_expr), p("st", e.v(st_var))),
    )


def cell_get(e, state, k_expr):
    """In a snippet: the value in a state's slot (a cell: a list of zero or one element, shared by the state's
    copies, so a nested scope's write reaches the scope owning the value). The traversal order produces every value
    before it is read (an empty cell would be a bug of it, failing the read)."""
    return e.call_m(e.mb.field(state, k_expr), "get", e.int_of(0))


def cell_set(e, state, k_expr, value):
    """In a snippet: a state's slot set to `value` (evaluated once)."""
    return e.seq(
        e.let("__cl", e.mb.field(state, k_expr)),
        e.if_else(
            e.eq(e.fld(e.v("__cl"), "len"), e.int_of(0)),
            e.push(e.v("__cl"), value),
            e.call_m(e.v("__cl"), "set", e.tup(e.int_of(0), value)),
        ),
    )


def _unwrap_slot(e, L, state, k_expr):
    return cell_get(e, state, k_expr)


def values(e, L, top):
    """`gen_val((codec, scope, port, st))`: the code of a port's value in the scope with state `st`;
    `gen_assign((codec, scope, port, st, value, write))`: the code storing `value` (a binding: it may be evaluated
    zero or one time) as the port's value when the port produces it in the pass (nothing when a higher priority
    producer wins, a check of the stored value for a derived producer that lost); `gen_eq((codec, net, a, b))`
    the code comparing two values of the net's type."""
    g = e.call_m0(e.v("codec"), "graph")
    store_of = e.fld(e.v("net"), "store")
    prelude = [
        e.let("net", ib_call(e, "net_of", e.v("port"))),
        e.let("pname", ib_call(e, "port_full_name", e.v("port"))),
        e.let("nid", e.fld(e.v("port"), "node", "id")),
        e.let("nt", L.call("net_type", e.v("codec"), e.v("net"))),
    ]

    def slot(kind, uid):
        return L.call("slot_key", e.s(kind), uid)

    def val_body():
        """Host statements returning the value cve of `port` (bound with `scope`, `st`)."""
        return e.match_of(
            store_of,
            "__s",
            None,
            p(
                "var",
                e.seq(
                    e.let("sc", _state_of(e, L, "scope", ib_call(e, "owner", e.v("net")), "st")),
                    e.let("k", slot("n", e.fld(e.v("net"), "uid"))),
                    ret_code(e, S(e, _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")))),
                ),
            ),
            p(
                "slice",
                e.seq(
                    e.let("sc", _state_of(e, L, "scope", e.fld(e.v("__s"), "seg", "scope"), "st")),
                    e.let("k", slot("s", e.fld(e.v("__s"), "seg", "uid"))),
                    e.let("start", e.fld(e.v("__s"), "start")),
                    e.let("len", e.fld(e.v("__s"), "len")),
                    e.if_else(
                        L.and_(e.eq(e.v("start"), e.int_of(0)), e.eq(e.v("len"), e.fld(e.v("__s"), "seg_len"))),
                        ret_code(e, S(e, _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")))),
                        ret_code(
                            e,
                            S(
                                e,
                                RT(
                                    e,
                                    "sublist",
                                    _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")),
                                    lo(e, "start"),
                                    lo(e, "len"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p(
                "bits",
                e.seq(
                    e.let("sc", _state_of(e, L, "scope", e.fld(e.v("__s"), "seg", "scope"), "st")),
                    e.let("k", slot("s", e.fld(e.v("__s"), "seg", "uid"))),
                    e.let("sb", e.fld(e.v("__s"), "start_bit")),
                    e.let("nb", e.fld(e.v("__s"), "bits")),
                    e.let("msb", e.fld(e.v("__s"), "msb")),
                    ret_code(
                        e,
                        S(
                            e,
                            e.call_m(
                                RT(
                                    e,
                                    "bits_get",
                                    _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")),
                                    lo(e, "sb"),
                                    lo(e, "nb"),
                                    lo(e, "msb"),
                                ),
                                "wrap",
                                lo(e, "nt"),
                            ),
                        ),
                    ),
                ),
            ),
        )

    cf_impl(
        e,
        top,
        "gen_val",
        body(
            e,
            *args(e, "gen_val", [("codec", codec_spec(e)), ("scope", "scope"), ("port", "port"), ("st", None)]),
            *prelude,
            val_body(),
        ),
    )
    st = graft(e, e.v("st"))
    value = graft(e, e.v("value"))
    assign = e.match_of(
        store_of,
        "__s",
        None,
        p(
            "var",
            e.seq(
                e.let("sc", _state_of(e, L, "scope", ib_call(e, "owner", e.v("net")), "st")),
                e.let("k", slot("n", e.fld(e.v("net"), "uid"))),
                ret_code(
                    e,
                    S(e, cell_set(e, graft(e, e.v("sc")), lo(e, "k"), value)),
                ),
            ),
        ),
        p(
            "slice",
            e.seq(
                e.let("sc", _state_of(e, L, "scope", e.fld(e.v("__s"), "seg", "scope"), "st")),
                e.let("k", slot("s", e.fld(e.v("__s"), "seg", "uid"))),
                e.let("start", e.fld(e.v("__s"), "start")),
                e.let("len", e.fld(e.v("__s"), "len")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.if_only(
                                e.not_(e.eq(e.fld(value, "len"), lo(e, "len"))),
                                throw(
                                    e,
                                    L,
                                    "range",
                                    e.cat(
                                        e.s("the value of "),
                                        lo(e, "pname"),
                                        e.s(" is "),
                                        e.to_str(e.fld(value, "len")),
                                        e.s(" bytes, not "),
                                        e.to_str(lo(e, "len")),
                                    ),
                                ),
                            ),
                            RT(
                                e,
                                "copy_into",
                                _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")),
                                lo(e, "start"),
                                value,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        p(
            "bits",
            e.seq(
                e.let("sc", _state_of(e, L, "scope", e.fld(e.v("__s"), "seg", "scope"), "st")),
                e.let("k", slot("s", e.fld(e.v("__s"), "seg", "uid"))),
                e.let("sb", e.fld(e.v("__s"), "start_bit")),
                e.let("nb", e.fld(e.v("__s"), "bits")),
                e.let("msb", e.fld(e.v("__s"), "msb")),
                ret_code(
                    e,
                    S(
                        e,
                        RT(
                            e,
                            "bits_set",
                            _unwrap_slot(e, L, graft(e, e.v("sc")), lo(e, "k")),
                            lo(e, "sb"),
                            lo(e, "nb"),
                            lo(e, "msb"),
                            e.call_m(value, "wrap", e.mb.types_long()),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_assign",
        body(
            e,
            *args(
                e,
                "gen_assign",
                [
                    ("codec", codec_spec(e)),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("st", None),
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            e.let("mode", ib_call(e, "assign_mode", e.v("port"), e.v("write"))),
            e.if_only(e.eq(e.v("mode"), e.int_of(0)), ret_code(e, S(e, e.seq()))),
            e.if_only(e.eq(e.v("mode"), e.int_of(1)), assign),
            # a derived producer that lost: its value must agree with the stored one
            e.let("cur", S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "port"), st))),
            e.let(
                "eq",
                S(
                    e,
                    G(
                        e,
                        "gen_eq",
                        lo(e, "codec"),
                        e.lower(key(e, e.fld(e.v("net"), "uid"))),
                        graft(e, e.v("cur")),
                        value,
                    ),
                ),
            ),
            ret_code(
                e,
                S(
                    e,
                    e.if_only(
                        e.not_(graft(e, e.v("eq"))),
                        throw(
                            e,
                            L,
                            "inconsistent",
                            e.cat(
                                e.s("the value derived by "),
                                lo(e, "pname"),
                                e.s(" is inconsistent with the one produced first"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    # gen_eq((codec, net, a, b)): byte lists element-wise, scalars by `==`; other values can't be compared
    del g
    cf_impl(
        e,
        top,
        "gen_eq",
        body(
            e,
            *args(e, "gen_eq", [("codec", codec_spec(e)), ("netk", "key"), ("x", None), ("y", None)]),
            e.let("net", e.call_m(e.v("codec"), "net_by", e.v("netk"))),
            e.let("ref", ib_call(e, "ptype_ref", L.first(e.fld(e.v("net"), "type")))),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__rv",
                L.panic(
                    e.s("values of "),
                    e.call(e.lower(e.fld(e.v("tm"), "ref_text")), e.v("ref")),
                    e.s(" can't be compared (net "),
                    ib_call(e, "net_describe", e.v("net")),
                    e.s(")"),
                ),
                p("bytes", ret_code(e, S(e, RT(e, "bytes_eq", graft(e, e.v("x")), graft(e, e.v("y")))))),
                *[
                    p(tag, ret_code(e, S(e, e.eq(graft(e, e.v("x")), graft(e, e.v("y"))))))
                    for tag in ["int", "bool", "float", "string"]
                ],
            ),
        ),
    )
