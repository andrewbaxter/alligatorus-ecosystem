"""inarybay-dynamic.atz, part two: the codec, the per-scope states and the constant functions composing the code of
values and their assignment (see inarybay_dynamic.py for the module's description).

Generated code keeps one state per scope run: a declared record of the codec's set with an `offset` (reading: the
byte offset in the stream, carried into nested scopes and back; writing: the offset in the scope's own output),
a `start` (the scope's start offset, for alignment), the `parent` state (nested scopes; outer values are reached
through it), `fixups` (a stream root that seeks: regions placed after everything else) and an option field per
value: one per net the scope owns (keyed by the net's uid), one per serial node's segment (the node's uid), one
per custom-like node's write result (`r` + the node's uid, when it has several inputs).
"""

from ..eco_mb import entry
from ..target_mb import (
    body,
    const_eval_in,
    fail_return,
    graft,
    loc,
    lowered_object_type,
    object_type,
    xx,
)
from .gen import cf_impl, codec_lookup
from .iby_snip import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    return_code,
    up,
)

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


def RT(builder, name, *args):
    """In a snippet: a call of the runtime function `name`."""
    if not args:
        return builder.call(up(builder, builder.use(name)), builder.tuple())
    return builder.call(up(builder, builder.use(name)), args[0] if len(args) == 1 else builder.tuple(*args))


def host_staged(builder, expr):
    """`staged_in` for a host helper yielding a plain code value: `expr` reads the generator's own state layout, so
    a compile error is a bug of the generator (a panic), never the module's."""
    return builder.match_eresult(
        const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)),
        "__r",
        builder.use("__r"),
        builder.module_builder.panic(builder.string("inarybay-dynamic: reading the generated state layout failed")),
    )


def throw(builder, library, kind, fields=(), offset=None):
    """In a snippet: throws the codec's error of the kind `kind` (its payload `fields`, (name, expression) pairs) at
    the node bound as `nid` (`offset` an int expression, none for a write error)."""
    off = (
        library.none(builder.module_builder.types_int())
        if offset is None
        else builder.call_method(
            builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()), "some", offset
        )
    )
    payload = builder.module_builder.as_(
        builder.record(*[entry(n, x) for n, x in fields]),
        up(builder, builder.field(builder.use("ek_" + kind + "_r"), "type")),
    )
    k = builder.module_builder.as_(
        builder.call(up(builder, builder.use("ekindv_" + kind)), payload), up(builder, builder.use("ekind_t"))
    )
    return builder.module_builder.throw_(
        builder.module_builder.as_(
            builder.record(entry("kind", k), entry("node", lower_use(builder, "nid")), entry("offset", off)),
            up(builder, builder.field(builder.use("err_r"), "type")),
        )
    )


def codec_spec(builder):
    return ("obj", lowered_object_type(builder, "codec"))


def codec_object(builder, library, top):
    """The codec: the schema, the graph, the state types and slots per scope, the graph values by key and the
    generated functions."""
    ck = builder.module_builder.types_constkey()
    value_map_t = builder.map_type(ck, builder.module_builder.eval_value())
    type_map_t = builder.map_type(ck, builder.module_builder.eval_type())
    T = lambda n: inarybay_field(builder, "types", n)  # noqa: E731
    fields = [
        ("schema", T("schema")),
        ("graph", builder.field(builder.use("tmd"), "graph", "type")),
        ("states", type_map_t),
        ("slots", builder.map_type(ck, builder.list_type(builder.field(builder.use("slot_r"), "type")))),
        ("nets", builder.map_type(ck, T("net"))),
        ("scopes", builder.map_type(ck, T("scope"))),
        ("nodes", builder.map_type(ck, T("node"))),
        ("ports", builder.map_type(ck, T("port"))),
        ("readers", value_map_t),
        ("writers", value_map_t),
        ("preads", value_map_t),
        ("pwrites", value_map_t),
    ]
    top.append(builder.let("codec", builder.define_object(builder.use("d"), "inarybay codec")))
    top.append(builder.object_implementation(builder.use("codec"), builder.record(*[entry(n, t_) for n, t_ in fields])))
    inner = lambda *xs: builder.field(builder.use("inner"), *xs)  # noqa: E731

    def method(name, arg_t, ret, body_):
        top.append(
            builder.method_implementation(
                builder.use("codec"),
                name,
                arg_t,
                builder.option_type_some(ret),
                builder.module_builder.option_none_type(),
                builder.stage(body_),
            )
        )

    for n, t_ in fields:
        method(n, builder.tuple(), t_, builder.sequence(builder.return_(inner(n))))

    def lookup(map_name, k, what):
        return codec_lookup(
            builder, inner(map_name), key(builder, k), library.panic(builder.string(what + " is not of this codec"))
        )

    for name, map_name, t_ in [
        ("scope_by", "scopes", T("scope")),
        ("node_by", "nodes", T("node")),
        ("port_by", "ports", T("port")),
    ]:
        method(name, ck, t_, lookup(map_name, builder.use("arg"), "the " + name[:-3]))
    method(
        "state",
        T("scope"),
        builder.module_builder.eval_type(),
        lookup("states", builder.field(builder.use("arg"), "uid"), "the scope"),
    )
    method("net_by", ck, T("net"), lookup("nets", builder.use("arg"), "the net"))
    method(
        "slots_list",
        T("scope"),
        builder.list_type(builder.field(builder.use("slot_r"), "type")),
        lookup("slots", builder.field(builder.use("arg"), "uid"), "the scope"),
    )
    # slot_type((scope, key)): the type of a scope's slot
    method(
        "slot_type",
        builder.tuple(T("scope"), ck),
        builder.module_builder.eval_type(),
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.foreach(
                    builder.call_method(
                        inner("slots"), "get", key(builder, builder.field(library.argument_element(0), "uid"))
                    ),
                    "__sl",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("__sl"), "key"), library.argument_element(1)),
                        builder.module_builder.return_to("m", builder.field(builder.use("__sl"), "type")),
                    ),
                ),
                library.panic(builder.string("no such slot")),
            ),
        ),
    )
    method(
        "reader",
        library.string_type(),
        builder.module_builder.eval_value(),
        lookup("readers", builder.use("arg"), "the prefix"),
    )
    method(
        "writer",
        library.string_type(),
        builder.module_builder.eval_value(),
        lookup("writers", builder.use("arg"), "the prefix"),
    )
    method(
        "pread",
        T("scope"),
        builder.module_builder.eval_value(),
        lookup("preads", builder.field(builder.use("arg"), "uid"), "the procedure"),
    )
    method(
        "pwrite",
        T("scope"),
        builder.module_builder.eval_value(),
        lookup("pwrites", builder.field(builder.use("arg"), "uid"), "the procedure"),
    )


def host(builder, library, top):
    """Host helpers: a net's value type, the state chain from a scope to an ancestor, a slot's key."""
    T = lambda n: inarybay_field(builder, "types", n)  # noqa: E731
    g = builder.call_method_no_argument(library.argument_element(0), "graph")
    type_of = lambda ref: builder.call_method(g, "type_of", ref)  # noqa: E731
    # net_type((codec, net)): the type of the net's value: fixed bytes a byte list, a bit field the unsigned int
    # carrying it, data its ref's type
    library.func(
        top,
        "net_type",
        builder.tuple(object_type(builder, "codec"), T("net")),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__t", library.first(builder.field(library.argument_element(1), "type"))),
            builder.return_(type_of(inarybay_call(builder, "ptype_ref", builder.use("__t")))),
        ),
    )
    # slot_key((kind, uid)): a state field's key: "n" a net, "s" a segment, "r" a write result, + the uid
    library.func(
        top,
        "slot_key",
        builder.tuple(library.string_type(), library.unique_type()),
        builder.module_builder.types_constkey(),
        builder.sequence(
            builder.return_(
                key(
                    builder,
                    builder.concatenate(
                        library.argument_element(0),
                        builder.call(
                            builder.eval_builtin("constkey_canonical"), key(builder, library.argument_element(1))
                        ),
                    ),
                )
            )
        ),
    )
    # chain({xx, loc, from, to, st}): the cve of the state of `to` (an ancestor of `from`, or `from`), reached from
    # `from`'s state `st` through `parent`
    cve_t = builder.module_builder.types_code_value()
    arg = library.argument
    library.func(
        top,
        "chain",
        builder.record(
            entry("xx", builder.module_builder.builtin("types", "expr_context")),
            entry("loc", builder.module_builder.builtin("types", "qexpr_id")),
            entry("from", T("scope")),
            entry("to", T("scope")),
            entry("st", cve_t),
        ),
        cve_t,
        builder.sequence(
            builder.let("__cvs", library.new_list(cve_t, arg("st"))),
            builder.let("__at", builder.record(entry("s", arg("from")))),
            library.while_(
                "__up",
                builder.not_(library.same(builder.field(builder.use("__at"), "s"), arg("to"))),
                builder.if_only(
                    library.empty(builder.field(builder.use("__at"), "s", "parent")),
                    library.panic(
                        builder.string("the scope "),
                        arg("to", "id"),
                        builder.string(" is not around "),
                        arg("from", "id"),
                    ),
                ),
                library.set_at(
                    builder.use("__cvs"),
                    builder.int_of(0),
                    host_staged(
                        builder,
                        builder.call_method(
                            builder.module_builder.field(
                                graft(builder, library.first(builder.use("__cvs"))), builder.string("parent")
                            ),
                            "get",
                            builder.int_of(0),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "s"),
                    builder.field(library.first(builder.field(builder.use("__at"), "s", "parent")), "scope"),
                ),
            ),
            builder.return_(library.first(builder.use("__cvs"))),
        ),
    )
    # proc_args_type((codec, procedure, read)): a procedure function's argument type: {reader, offset} (or
    # {writer, value}) and a field per parameter
    rmap = builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    library.func(
        top,
        "proc_args_type",
        builder.tuple(object_type(builder, "codec"), T("scope"), library.bool_type()),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__m", rmap),
            builder.if_else(
                library.argument_element(2),
                builder.sequence(
                    builder.call_method(
                        builder.use("__m"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("reader")),
                            builder.module_builder.as_(
                                lowered_object_type(builder, "reader"), builder.module_builder.eval_type()
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("__m"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("offset")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                ),
                builder.sequence(
                    builder.call_method(
                        builder.use("__m"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("writer")),
                            builder.module_builder.as_(
                                lowered_object_type(builder, "writer"), builder.module_builder.eval_type()
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("__m"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("value")),
                            library.call(
                                "net_type",
                                library.argument_element(0),
                                inarybay_call(
                                    builder, "net_of", inarybay_call(builder, "root_port", library.argument_element(1))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(library.argument_element(1), "params"),
                "__pp",
                builder.call_method(
                    builder.use("__m"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("__pp"), "name")),
                        library.call(
                            "net_type",
                            library.argument_element(0),
                            inarybay_call(builder, "net_of", builder.field(builder.use("__pp"), "port")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.call(builder.module_builder.builtin("types", "record"), builder.use("__m"))),
        ),
    )


def _state_of(builder, library, from_var, to_expr, st_var):
    """Host: the cve of the state of the scope `to_expr` from the scope bound as `from_var` with state cve
    `st_var`."""
    return library.call(
        "chain",
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("from", builder.use(from_var)),
            entry("to", to_expr),
            entry("st", builder.use(st_var)),
        ),
    )


def cell_get(builder, state, k_expr):
    """In a snippet: the value in a state's slot (a cell: a list of zero or one element, shared by the state's
    copies, so a nested scope's write reaches the scope owning the value). The traversal order produces every value
    before it is read (an empty cell would be a bug of it, failing the read)."""
    return builder.call_method(builder.module_builder.field(state, k_expr), "get", builder.int_of(0))


def cell_set(builder, state, k_expr, value):
    """In a snippet: a state's slot set to `value` (evaluated once)."""
    return builder.sequence(
        builder.let("__cl", builder.module_builder.field(state, k_expr)),
        builder.if_else(
            builder.equal(builder.field(builder.use("__cl"), "len"), builder.int_of(0)),
            builder.push(builder.use("__cl"), value),
            builder.call_method(builder.use("__cl"), "set", builder.tuple(builder.int_of(0), value)),
        ),
    )


def _unwrap_slot(builder, library, state, k_expr):
    return cell_get(builder, state, k_expr)


def values(builder, library, top):
    """`gen_val((codec, scope, port, st))`: the code of a port's value in the scope with state `st`;
    `gen_assign((codec, scope, port, st, value, write))`: the code storing `value` (a binding: it may be evaluated
    zero or one time) as the port's value when the port produces it in the pass (nothing when a higher priority
    producer wins, a check of the stored value for a derived producer that lost); `gen_eq((codec, net, a, b))`
    the code comparing two values of the net's type."""
    g = builder.call_method_no_argument(builder.use("codec"), "graph")
    store_of = builder.field(builder.use("net"), "store")
    prelude = [
        builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
        builder.let("pname", inarybay_call(builder, "port_full_name", builder.use("port"))),
        builder.let("nid", builder.field(builder.use("port"), "node", "id")),
        builder.let("nt", library.call("net_type", builder.use("codec"), builder.use("net"))),
    ]

    def slot(kind, uid):
        return library.call("slot_key", builder.string(kind), uid)

    def val_body():
        """Host statements returning the value cve of `port` (bound with `scope`, `st`)."""
        return builder.match_of(
            store_of,
            "__s",
            None,
            entry(
                "var",
                builder.sequence(
                    builder.let(
                        "sc",
                        _state_of(builder, library, "scope", inarybay_call(builder, "owner", builder.use("net")), "st"),
                    ),
                    builder.let("k", slot("n", builder.field(builder.use("net"), "uid"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            _unwrap_slot(builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")),
                        ),
                    ),
                ),
            ),
            entry(
                "slice",
                builder.sequence(
                    builder.let(
                        "sc",
                        _state_of(builder, library, "scope", builder.field(builder.use("__s"), "seg", "scope"), "st"),
                    ),
                    builder.let("k", slot("s", builder.field(builder.use("__s"), "seg", "uid"))),
                    builder.let("start", builder.field(builder.use("__s"), "start")),
                    builder.let("len", builder.field(builder.use("__s"), "len")),
                    builder.if_else(
                        library.and_(
                            builder.equal(builder.use("start"), builder.int_of(0)),
                            builder.equal(builder.use("len"), builder.field(builder.use("__s"), "seg_len")),
                        ),
                        return_code(
                            builder,
                            snippet(
                                builder,
                                _unwrap_slot(
                                    builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")
                                ),
                            ),
                        ),
                        return_code(
                            builder,
                            snippet(
                                builder,
                                RT(
                                    builder,
                                    "sublist",
                                    _unwrap_slot(
                                        builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")
                                    ),
                                    lower_use(builder, "start"),
                                    lower_use(builder, "len"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "bits",
                builder.sequence(
                    builder.let(
                        "sc",
                        _state_of(builder, library, "scope", builder.field(builder.use("__s"), "seg", "scope"), "st"),
                    ),
                    builder.let("k", slot("s", builder.field(builder.use("__s"), "seg", "uid"))),
                    builder.let("sb", builder.field(builder.use("__s"), "start_bit")),
                    builder.let("nb", builder.field(builder.use("__s"), "bits")),
                    builder.let("msb", builder.field(builder.use("__s"), "msb")),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.call_method(
                                RT(
                                    builder,
                                    "bits_get",
                                    _unwrap_slot(
                                        builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")
                                    ),
                                    lower_use(builder, "sb"),
                                    lower_use(builder, "nb"),
                                    lower_use(builder, "msb"),
                                ),
                                "wrap",
                                lower_use(builder, "nt"),
                            ),
                        ),
                    ),
                ),
            ),
        )

    cf_impl(
        builder,
        top,
        "gen_val",
        body(
            builder,
            *arguments(
                builder, "gen_val", [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port"), ("st", None)]
            ),
            *prelude,
            val_body(),
        ),
    )
    st = graft(builder, builder.use("st"))
    value = graft(builder, builder.use("value"))
    assign = builder.match_of(
        store_of,
        "__s",
        None,
        entry(
            "var",
            builder.sequence(
                builder.let(
                    "sc",
                    _state_of(builder, library, "scope", inarybay_call(builder, "owner", builder.use("net")), "st"),
                ),
                builder.let("k", slot("n", builder.field(builder.use("net"), "uid"))),
                return_code(
                    builder,
                    snippet(
                        builder, cell_set(builder, graft(builder, builder.use("sc")), lower_use(builder, "k"), value)
                    ),
                ),
            ),
        ),
        entry(
            "slice",
            builder.sequence(
                builder.let(
                    "sc", _state_of(builder, library, "scope", builder.field(builder.use("__s"), "seg", "scope"), "st")
                ),
                builder.let("k", slot("s", builder.field(builder.use("__s"), "seg", "uid"))),
                builder.let("start", builder.field(builder.use("__s"), "start")),
                builder.let("len", builder.field(builder.use("__s"), "len")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.equal(builder.field(value, "len"), lower_use(builder, "len"))),
                                throw(
                                    builder,
                                    library,
                                    "length",
                                    [("len", builder.field(value, "len")), ("expected", lower_use(builder, "len"))],
                                ),
                            ),
                            RT(
                                builder,
                                "copy_into",
                                _unwrap_slot(
                                    builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")
                                ),
                                lower_use(builder, "start"),
                                value,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        entry(
            "bits",
            builder.sequence(
                builder.let(
                    "sc", _state_of(builder, library, "scope", builder.field(builder.use("__s"), "seg", "scope"), "st")
                ),
                builder.let("k", slot("s", builder.field(builder.use("__s"), "seg", "uid"))),
                builder.let("sb", builder.field(builder.use("__s"), "start_bit")),
                builder.let("nb", builder.field(builder.use("__s"), "bits")),
                builder.let("msb", builder.field(builder.use("__s"), "msb")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        RT(
                            builder,
                            "bits_set",
                            _unwrap_slot(builder, library, graft(builder, builder.use("sc")), lower_use(builder, "k")),
                            lower_use(builder, "sb"),
                            lower_use(builder, "nb"),
                            lower_use(builder, "msb"),
                            builder.call_method(value, "wrap", builder.module_builder.types_long()),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_assign",
        body(
            builder,
            *arguments(
                builder,
                "gen_assign",
                [
                    ("codec", codec_spec(builder)),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("st", None),
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            builder.let("mode", inarybay_call(builder, "assign_mode", builder.use("port"), builder.use("write"))),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(0)),
                return_code(builder, snippet(builder, builder.sequence())),
            ),
            builder.if_only(builder.equal(builder.use("mode"), builder.int_of(1)), assign),
            # a derived producer that lost: its value must agree with the stored one
            builder.let(
                "cur",
                snippet(
                    builder,
                    constant_call(
                        builder,
                        "gen_val",
                        lower_use(builder, "codec"),
                        lower_key(builder, "scope"),
                        lower_key(builder, "port"),
                        st,
                    ),
                ),
            ),
            builder.let(
                "eq",
                snippet(
                    builder,
                    constant_call(
                        builder,
                        "gen_eq",
                        lower_use(builder, "codec"),
                        builder.lower(key(builder, builder.field(builder.use("net"), "uid"))),
                        graft(builder, builder.use("cur")),
                        value,
                    ),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.if_only(
                        builder.not_(graft(builder, builder.use("eq"))),
                        throw(builder, library, "inconsistent"),
                    ),
                ),
            ),
        ),
    )
    # gen_eq((codec, net, a, b)): byte lists element-wise, scalars by `==`; other values can't be compared (the
    # schema's error: the constant function's)
    del g
    cf_impl(
        builder,
        top,
        "gen_eq",
        body(
            builder,
            *arguments(builder, "gen_eq", [("codec", codec_spec(builder)), ("netk", "key"), ("x", None), ("y", None)]),
            builder.let("net", builder.call_method(builder.use("codec"), "net_by", builder.use("netk"))),
            builder.let(
                "ref", inarybay_call(builder, "ptype_ref", library.first(builder.field(builder.use("net"), "type")))
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__rv",
                fail_return(builder)(
                    builder.concatenate(
                        builder.string("inarybay-dynamic: values of "),
                        builder.call(builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("ref")),
                        builder.string(" can't be compared (net "),
                        inarybay_call(builder, "net_describe", builder.use("net")),
                        builder.string(")"),
                    )
                ),
                entry(
                    "bytes",
                    return_code(
                        builder,
                        snippet(
                            builder,
                            RT(builder, "bytes_eq", graft(builder, builder.use("x")), graft(builder, builder.use("y"))),
                        ),
                    ),
                ),
                *[
                    entry(
                        tag,
                        return_code(
                            builder,
                            snippet(
                                builder,
                                builder.equal(graft(builder, builder.use("x")), graft(builder, builder.use("y"))),
                            ),
                        ),
                    )
                    for tag in ["int", "bool", "float", "string"]
                ],
            ),
        ),
    )
