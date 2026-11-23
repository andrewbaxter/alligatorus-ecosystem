"""inarybay-llvm.atz, part two: the codec, `build`, the scopes' states and the constant functions composing the code
of values (see inarybay_llvm.py for the module's description).

Generated code keeps one state per scope run, a local record binding named by the scope's key (`codec.state_key`):
an option per net the scope owns (the net's value; none until produced), a `usize` per fixed range (reading: where
its bytes start in the input) and an option of bytes per serial node (writing: its segment). A node's code reaches
the state of its own scope and of every scope around it by name, as the blocks nest. Reading, the input is the
byte pointer `__data` and the end `__end` of the current region (a sized region shadows it), the position `__pos`
and `__start` (the scope's start, for alignment); writing, the output is the byte vec `__out` of the current scope
(a nested scope's is a buffer of its own, its block's value), and a value whose net a structure yields (a scope's
root, an object's field) is not stored but read through what yields it.
"""

from .. import target_mb as tm
from ..eco_mb import entry
from ..target_mb import (
    argument,
    body,
    errors_type,
    fail_errors,
    fail_return,
    graft,
    host_call_record,
    loc,
    must_ok,
    record_target,
    unwrap_code_value_method,
    unwrap_method,
    xx,
)
from .gen import cf_impl, codec_lookup, gen_body, parts_object
from .iby_snip import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    push_code,
    return_code,
    sequence_codes,
    up,
)
from .inarybay_llvm_rt import ERROR_KINDS

# Passes: reading, writing's value phase, writing's stream phase.
READ, WRITE, STREAM = 0, 1, 2

CONST_FNS = [
    "gen_init",
    "gen_scope",
    "gen_scope_stop",
    "gen_scope_tag",
    "gen_nodes",
    "gen_val",
    "gen_named",
    "gen_take",
    "gen_assign",
    "gen_eq",
    "gen_node_read",
    "gen_node_write",
    "gen_node",
    "gen_args",
    "gen_results",
    "gen_spread",
    "gen_read_top",
    "gen_write_top",
    "gen_proc_read",
    "read",
    "write",
]


def M(builder, name):
    """A module binding (a type, a dependency, a constructor) in a snippet."""
    return up(builder, builder.use(name))


def LIB(builder, name):
    """An llvm-ir binding in a snippet."""
    return up(builder, builder.field(builder.use("lib"), name))


def i32(builder, x):
    """`x` as an i32 (a bit width)."""
    return builder.module_builder.as_(x, M(builder, "t_i32"))


def usize(builder, x):
    """`x` as a usize (a position, a length, a byte count)."""
    return builder.module_builder.as_(x, M(builder, "t_usize"))


def wrap(builder, x, ty_expr):
    return builder.call(builder.field(x, "wrap"), ty_expr)


def RT(builder, name, *args):
    """In a snippet: a call of the runtime function `name`."""
    return builder.call(M(builder, name), args[0] if len(args) == 1 else builder.tuple(*args))


def trap(builder):
    return builder.call(LIB(builder, "trap"), builder.tuple())


def state(builder, var="stk"):
    """In a snippet: the state binding whose key is the host local `var`."""
    return builder.module_builder.scope_use_key(lower_use(builder, var))


def field(builder, base, key_var):
    return builder.module_builder.field(base, lower_use(builder, key_var))


def throw(builder, kind, fields=(), offset=None):
    """In a snippet: throws the codec's error of `kind` (its payload `fields`, (name, expression) pairs) at the node
    whose id the host local `nid` holds (a C string dependency), `offset` a usize expression, the input position
    (None: a write error, its offset `none`)."""
    payload = (
        builder.module_builder.as_(builder.record(*[entry(n, x) for n, x in fields]), M(builder, "ekp_" + kind))
        if ERROR_KINDS[kind]
        else builder.tuple()
    )
    err = builder.module_builder.as_(
        builder.record(
            entry("kind", builder.call(M(builder, "ek_" + kind), payload)),
            entry(
                "node",
                builder.module_builder.field(
                    builder.call(lower_use(builder, "nid"), builder.tuple()), builder.number(0)
                ),
            ),
            entry("offset", position(builder, offset)),
        ),
        M(builder, "err_t"),
    )
    return builder.call(LIB(builder, "throw"), err)


def position(builder, offset):
    """In a snippet: the input position `offset` (a usize expression) as the error's and a node function's
    `offset`: `some` of it, `none` for None (writing: a writer has no input position)."""
    if offset is None:
        return builder.call(M(builder, "ou_none"), builder.tuple())
    return builder.call(M(builder, "ou_some"), offset)


def bytes_new(builder):
    """In a snippet: an empty owned byte vec of the codec's graph (`bnew`, a host local)."""
    return builder.call(lower_use(builder, "bnew"), builder.tuple())


def copy_bytes(builder, bind, ptr_expr, n_expr):
    """Snippet statements binding `bind` to a new owned byte vec holding the `n_expr` bytes at `ptr_expr`."""
    return [
        builder.let(bind + "_n", n_expr),
        builder.let(bind, bytes_new(builder)),
        builder.call(builder.field(builder.use(bind), "zeroed"), builder.use(bind + "_n")),
        RT(
            builder,
            "iby_copy",
            builder.module_builder.field(builder.use(bind), M(builder, "vec_data_key")),
            ptr_expr,
            builder.use(bind + "_n"),
        ),
    ]


def codec_spec(builder):
    return ("obj", builder.lower(builder.field(builder.use("codec"), "type")))


# --- the codec ---

NET_PARTS = [
    ("type", "eval_type"),
    ("opt", "eval_type"),
    ("ref", "eval_type"),
    ("some", "types_lower_empty"),
    ("none", "types_lower_empty"),
    ("lent", "eval_type"),
]


def codec_object(builder, top):
    """The codec: the schema, the graph, the graph values by uid key, each net's types (`netinfo`), each scope's
    state type and key, each node's id (a C string dependency), each literal's data (a data dependency, by the
    literal's key: inarybay_llvm_nodes.lit_lets), the generated functions by prefix (readers, writers) and by
    procedure uid; the byte vec the graph's bytes are; `taken`, the nets whose value reading code has moved out of
    its slot so far (a later read of one is a generation error)."""
    parts_object(builder, top, "netinfo", "inarybay-llvm net", NET_PARTS)
    ck = builder.module_builder.types_constkey()
    T = lambda n: inarybay_field(builder, "types", n)  # noqa: E731
    le = builder.module_builder.eval_value()  # a dependency (a host value)
    fields = [
        ("schema", T("schema")),
        ("graph", builder.field(builder.use("tml"), "graph", "type")),
        ("bytes", builder.field(builder.use("tml"), "vecinfo", "type")),
        ("nets", builder.map_type(ck, T("net"))),
        ("scopes", builder.map_type(ck, T("scope"))),
        ("nodes", builder.map_type(ck, T("node"))),
        ("ports", builder.map_type(ck, T("port"))),
        ("netinfos", builder.map_type(ck, builder.field(builder.use("netinfo"), "type"))),
        ("states", builder.map_type(ck, builder.module_builder.eval_type())),
        ("wstates", builder.map_type(ck, builder.module_builder.eval_type())),
        ("results", builder.map_type(ck, builder.module_builder.eval_type())),
        ("ids", builder.map_type(ck, le)),
        ("readers", builder.map_type(builder.module_builder.types_string(), le)),
        ("writers", builder.map_type(builder.module_builder.types_string(), le)),
        ("wvals", builder.map_type(builder.module_builder.types_string(), builder.module_builder.eval_type())),
        ("rport", builder.map_type(ck, builder.list_type(ck))),
        ("relem", builder.map_type(ck, builder.list_type(ck))),
        ("preads", builder.map_type(ck, le)),
        ("pwrites", builder.map_type(ck, le)),
        ("lits", builder.map_type(ck, le)),
        ("taken", builder.map_type(ck, builder.module_builder.types_int_box())),
        ("boxes", builder.map_type(ck, builder.field(builder.use("tm"), "handle", "type"))),
    ]
    top.append(builder.let("codec", builder.define_object(builder.use("d"), "inarybay-llvm codec")))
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
        """`what`: text, or an expression naming the missing thing."""
        what = builder.string(what) if isinstance(what, str) else what
        return codec_lookup(
            builder,
            inner(map_name),
            k,
            builder.module_builder.panic(
                builder.concatenate(builder.string("inarybay-llvm: "), what, builder.string(" is not of this codec"))
            ),
        )

    for name, map_name, t_ in [
        ("scope_by", "scopes", T("scope")),
        ("node_by", "nodes", T("node")),
        ("port_by", "ports", T("port")),
        ("net_by", "nets", T("net")),
        ("info_by", "netinfos", builder.field(builder.use("netinfo"), "type")),
        ("id_by", "ids", le),
    ]:
        method(name, ck, t_, lookup(map_name, builder.use("arg"), "the " + name[:-3]))
    method(
        "state",
        T("scope"),
        builder.module_builder.eval_type(),
        lookup("states", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "wstate",
        T("scope"),
        builder.module_builder.eval_type(),
        lookup("wstates", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "result",
        T("scope"),
        builder.module_builder.eval_type(),
        lookup("results", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "info",
        T("net"),
        builder.field(builder.use("netinfo"), "type"),
        lookup("netinfos", key(builder, builder.field(builder.use("arg"), "uid")), "the net"),
    )
    method("reader", builder.module_builder.types_string(), le, lookup("readers", builder.use("arg"), "the prefix"))
    method("writer", builder.module_builder.types_string(), le, lookup("writers", builder.use("arg"), "the prefix"))
    method(
        "wval",
        builder.module_builder.types_string(),
        builder.module_builder.eval_type(),
        lookup("wvals", builder.use("arg"), "the prefix"),
    )
    proc = builder.concatenate(builder.string("the procedure "), builder.field(builder.use("arg"), "id"))
    method("pread", T("scope"), le, lookup("preads", key(builder, builder.field(builder.use("arg"), "uid")), proc))
    method("pwrite", T("scope"), le, lookup("pwrites", key(builder, builder.field(builder.use("arg"), "uid")), proc))


def slot_key(builder, kind, uid):
    """A state field's key, in a host body: "n" a net's value, "p" a fixed range's position, "s" a segment, "r" a
    custom node's write result, then the uid's canonical text."""
    return key(
        builder,
        builder.concatenate(
            builder.string(kind), builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))
        ),
    )


def state_key(builder, uid):
    """The state binding's name for a scope (by its uid), in a host body."""
    return key(
        builder,
        builder.concatenate(
            builder.string("__iby_st"), builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))
        ),
    )


def root_name(builder, uid):
    """The name of the binding a structure yields a net's value through (writing: a scope's root; a procedure's
    parameter, also reading), by the net's uid, in a host body: a string (a function's parameter name)."""
    return builder.concatenate(
        builder.string("__iby_x"), builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))
    )


def root_key(builder, uid):
    return key(builder, root_name(builder, uid))


def slots_object(builder, top):
    """A scope's slots: the uids (keys) of the nets it owns (held in variables), of its fixed ranges and of its
    serial nodes."""
    ck = builder.module_builder.types_constkey()
    parts = [("nets", builder.list_type(ck)), ("ranges", builder.list_type(ck)), ("segs", builder.list_type(ck))]
    top.append(builder.let("slots", builder.define_object(builder.use("d"), "inarybay-llvm slots")))
    top.append(builder.object_implementation(builder.use("slots"), builder.record(*[entry(n, t_) for n, t_ in parts])))
    for n, t_ in parts:
        top.append(
            builder.method_implementation(
                builder.use("slots"),
                n,
                builder.tuple(),
                builder.option_type_some(t_),
                builder.module_builder.option_none_type(),
                builder.stage(builder.sequence(builder.return_(builder.field(builder.use("inner"), n)))),
            )
        )


def collect(builder, top):
    """`collect((codec, scope))`: the scope and those nested in it (not entering procedures) registered: scopes,
    nodes, ports, nets by uid key; `slots_of((codec, scope))` the scope's slots."""
    T = lambda n: inarybay_field(builder, "types", n)  # noqa: E731
    c = builder.module_builder.field(builder.use("arg"), builder.number(0))
    sc = builder.module_builder.field(builder.use("arg"), builder.number(1))
    put = lambda map_, k, v: builder.call_method(map_, "put", builder.tuple(key(builder, k), v))  # noqa: E731
    tm.set_function(
        builder,
        top,
        "inarybay_llvm",
        "collect",
        builder.tuple(builder.field(builder.use("codec"), "type"), T("scope")),
        None,
        builder.sequence(
            put(builder.call_method_no_argument(c, "scopes"), builder.field(sc, "uid"), sc),
            builder.foreach(
                builder.field(sc, "nodes"),
                "__n",
                builder.sequence(
                    put(
                        builder.call_method_no_argument(c, "nodes"),
                        builder.field(builder.use("__n"), "uid"),
                        builder.use("__n"),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__n"), "ports"),
                        "__p",
                        builder.sequence(
                            put(
                                builder.call_method_no_argument(c, "ports"),
                                builder.field(builder.use("__p"), "uid"),
                                builder.use("__p"),
                            ),
                            builder.let("__net", inarybay_call(builder, "net_of", builder.use("__p"))),
                            put(
                                builder.call_method_no_argument(c, "nets"),
                                builder.field(builder.use("__net"), "uid"),
                                builder.use("__net"),
                            ),
                        ),
                    ),
                    builder.foreach(
                        inarybay_call(builder, "nested", builder.use("__n")),
                        "__s",
                        builder.call(builder.lower(builder.use("collect")), builder.tuple(c, builder.use("__s"))),
                    ),
                ),
            ),
        ),
        declare=False,
    )
    ck = builder.module_builder.types_constkey()
    tm.set_function(
        builder,
        top,
        "inarybay_llvm",
        "slots_of",
        T("scope"),
        builder.field(builder.use("slots"), "type"),
        builder.sequence(
            builder.let("__nets", builder.list_new(ck)),
            builder.foreach(
                inarybay_call(builder, "all_nets", builder.use("arg")),
                "__net",
                builder.if_only(
                    builder.equal(
                        builder.field(inarybay_call(builder, "owner", builder.use("__net")), "uid"),
                        builder.field(builder.use("arg"), "uid"),
                    ),
                    builder.match_of(
                        builder.field(builder.use("__net"), "store"),
                        "__st",
                        builder.sequence(),
                        entry(
                            "var",
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.field(builder.use("__net"), "type"), "len"),
                                        builder.int_of(0),
                                    )
                                ),
                                builder.push(
                                    builder.use("__nets"), key(builder, builder.field(builder.use("__net"), "uid"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__ranges", builder.list_new(ck)),
            builder.let("__segs", builder.list_new(ck)),
            builder.foreach(
                builder.field(builder.use("arg"), "serial_nodes"),
                "__n",
                builder.sequence(
                    builder.push(builder.use("__segs"), key(builder, builder.field(builder.use("__n"), "uid"))),
                    builder.match_of(
                        builder.field(builder.use("__n"), "kind"),
                        "__k",
                        builder.sequence(),
                        entry(
                            "fixed_range",
                            builder.push(
                                builder.use("__ranges"), key(builder, builder.field(builder.use("__n"), "uid"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("slots"), "new")),
                    builder.record(
                        entry("nets", builder.use("__nets")),
                        entry("ranges", builder.use("__ranges")),
                        entry("segs", builder.use("__segs")),
                    ),
                )
            ),
        ),
        declare=False,
    )


def tml(builder, name, *fields):
    """A themodel-llvm failing host function's result in a constant function's body (its errors leave it)."""
    return unwrap_method(
        builder,
        builder.call(builder.lower(builder.field(builder.use("tml"), name)), builder.record(*fields)),
        builder.module_builder.types_code_value(),
    )


def _tml_ok(builder, name, *fields):
    """A themodel-llvm failing host function's result in a failing host function's body (its errors leave it)."""
    return must_ok(
        builder, builder.call(builder.lower(builder.field(builder.use("tml"), name)), builder.record(*fields))
    )


def tm_ref(builder, name, *args_):
    """themodel's `ref.<name>(args)` (a ref constructor) in a host body."""
    r = builder.lower(builder.field(builder.use("tm"), "ref"))
    return builder.call(builder.field(r, name), builder.tuple() if not args_ else args_[0])


def _gen_body(builder, name, *extra):
    """A generated function's body (gen.gen_body over the scope `s` by its key)."""
    return gen_body(builder, name, lower_key(builder, "s"), *extra)


def build(builder, top):
    """`build_h({xx, loc, schema, graph})` (a failing host function): the codec (a host object: the constant
    functions of a caller lower it into the code they make), the schema validated, every type made in the context
    `xx`, the generated functions declared (dependencies: a module gets each when its code first uses it). A
    schema is a record (no constant), so a caller builds it where it calls this: in a constant function's body."""
    T = lambda n: inarybay_field(builder, "types", n)  # noqa: E731
    ck = builder.module_builder.types_constkey()
    le = builder.module_builder.eval_value()
    g = argument(builder, "graph")
    c = builder.use("c")
    xl = [entry("xx", xx(builder)), entry("loc", loc(builder))]
    lib = lambda n: builder.lower(builder.field(builder.use("lib"), n))  # noqa: E731

    def info_of(ref):
        """Host statements binding `__ni` to the netinfo of a value of the ref `ref`: its type, its option's types and
        constructors, and `lent`, the one type a value of the net is lent as (`lend_of`; a borrow type made once here:
        types compare by identity, so every lending site shares it)."""
        ht = builder.lower(builder.field(builder.use("tm"), "handle", "type"))
        return [
            builder.let("__ty0", _tml_ok(builder, "type_of", *xl, entry("graph", g), entry("ref", ref))),
            # a net of a named type the graph boxes (themodel-llvm: a type holding itself) carries the type itself:
            # `type_of` is the box, what a holder (a field, a payload, an element) stores; the holder boxes the value
            # it takes and reads its own through the box (inarybay_llvm_nodes `_box_*`, gen_val); its slot is an
            # option over the type itself (`option_of_type`)
            builder.let(
                "__bh",
                builder.match_of(
                    builder.call_method_no_argument(ref, "view"),
                    "__rn",
                    builder.option_none(ht),
                    entry(
                        "named",
                        builder.if_else(
                            builder.call_method(g, "boxed", builder.field(builder.use("__rn"), "handle")),
                            builder.option_some(ht, builder.field(builder.use("__rn"), "handle")),
                            builder.option_none(ht),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__ty",
                builder.if_else(
                    builder.field(builder.use("__bh"), "is_some"),
                    builder.call_method(g, "type", builder.field(builder.use("__bh"), "value")),
                    builder.use("__ty0"),
                ),
            ),
            builder.let(
                "__oi",
                builder.if_else(
                    builder.field(builder.use("__bh"), "is_some"),
                    _tml_ok(builder, "option_of_type", *xl, entry("graph", g), entry("type", builder.use("__ty"))),
                    _tml_ok(builder, "option_of", *xl, entry("graph", g), entry("ref", tm_ref(builder, "option", ref))),
                ),
            ),
            builder.let(
                "__lt",
                lend_of(
                    builder,
                    ref,
                    builder.use("__ty"),
                    builder.call_method_no_argument(g, "bytes"),
                    lambda name, r: _tml_ok(builder, name, *xl, entry("graph", g), entry("ref", r)),
                ),
            ),
            builder.let(
                "__ni",
                builder.call(
                    builder.lower(builder.field(builder.use("netinfo"), "new")),
                    builder.record(
                        entry("type", builder.use("__ty")),
                        entry("opt", builder.call_method_no_argument(builder.use("__oi"), "type")),
                        entry("ref", builder.call_method_no_argument(builder.use("__oi"), "ref")),
                        entry("some", builder.call_method_no_argument(builder.use("__oi"), "some")),
                        entry("none", builder.call_method_no_argument(builder.use("__oi"), "none")),
                        entry("lent", builder.use("__lt")),
                    ),
                ),
            ),
        ]

    def fn_throws_l(params, ret):
        return builder.call(
            lib("h_fn_throws"),
            builder.record(
                entry("params", params), entry("ret", ret), entry("throws", builder.lower(builder.use("err_t")))
            ),
        )

    def fn_throws(params, ret):
        return fn_throws_l(builder.list_new(builder.module_builder.eval_type(), *params), ret)

    def lend(net):
        """The type a value of the net is lent to a procedure as (the net's `lent`)."""
        return builder.call_method_no_argument(builder.call_method(c, "info", net), "lent")

    def root_type(scope):
        return builder.call_method_no_argument(
            builder.call_method(
                c, "info", inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", scope))
            ),
            "type",
        )

    def res_type(rt):
        """Statements binding `__rm`, the result record's fields."""
        m = builder.map_new(ck, builder.module_builder.eval_type())
        return [
            builder.let("__rm", m),
            builder.call_method(builder.use("__rm"), "put", builder.tuple(key(builder, builder.string("value")), rt)),
            builder.call_method(
                builder.use("__rm"),
                "put",
                builder.tuple(
                    key(builder, builder.string("pos")),
                    builder.module_builder.as_(lib("usize"), builder.module_builder.eval_type()),
                ),
            ),
        ]

    body_ = builder.sequence(
        builder.let("schema", argument(builder, "schema")),
        inarybay_call(builder, "validate_schema", builder.use("schema")),
        builder.let(
            "c",
            builder.call(
                builder.lower(builder.field(builder.use("codec"), "new")),
                builder.record(
                    entry("schema", builder.use("schema")),
                    entry("graph", g),
                    entry("bytes", builder.call_method_no_argument(g, "bytes")),
                    *[
                        entry(n, builder.map_new(ck, t_))
                        for n, t_ in [
                            ("nets", builder.lower(T("net"))),
                            ("scopes", builder.lower(T("scope"))),
                            ("nodes", builder.lower(T("node"))),
                            ("ports", builder.lower(T("port"))),
                            ("netinfos", builder.lower(builder.field(builder.use("netinfo"), "type"))),
                            ("states", builder.module_builder.eval_type()),
                            ("wstates", builder.module_builder.eval_type()),
                            ("results", builder.module_builder.eval_type()),
                            ("ids", le),
                            ("preads", le),
                            ("pwrites", le),
                            ("lits", le),
                        ]
                    ],
                    entry("taken", builder.map_new(ck, builder.module_builder.types_int_box())),
                    entry(
                        "boxes", builder.map_new(ck, builder.lower(builder.field(builder.use("tm"), "handle", "type")))
                    ),
                    entry("readers", builder.map_new(builder.module_builder.types_string(), le)),
                    entry("writers", builder.map_new(builder.module_builder.types_string(), le)),
                    entry(
                        "wvals",
                        builder.map_new(builder.module_builder.types_string(), builder.module_builder.eval_type()),
                    ),
                    entry("rport", builder.map_new(ck, builder.list_type(ck))),
                    entry("relem", builder.map_new(ck, builder.list_type(ck))),
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("schema"), "tops"),
            "s",
            builder.call(builder.lower(builder.use("collect")), builder.tuple(c, builder.use("s"))),
        ),
        builder.foreach(
            builder.field(builder.use("schema"), "procs"),
            "s",
            builder.call(builder.lower(builder.use("collect")), builder.tuple(c, builder.use("s"))),
        ),
        # each net's types (a serial range's bytes or bits are its ref's type, as `ptype_ref` maps them)
        builder.foreach(
            builder.call_method_no_argument(c, "nets"),
            "__ne",
            builder.sequence(
                builder.let("__net", builder.field(builder.use("__ne"), "value")),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.field(builder.use("__net"), "type"), "len"), builder.int_of(0)
                        )
                    ),
                    builder.sequence(
                        builder.let(
                            "__r",
                            inarybay_call(
                                builder,
                                "ptype_ref",
                                builder.call_method(
                                    builder.field(builder.use("__net"), "type"), "get", builder.int_of(0)
                                ),
                            ),
                        ),
                        *info_of(builder.use("__r")),
                        builder.call_method(
                            builder.call_method_no_argument(c, "netinfos"),
                            "put",
                            builder.tuple(builder.field(builder.use("__ne"), "key"), builder.use("__ni")),
                        ),
                        # a net of a named type the graph boxes (themodel-llvm: a type holding itself): its value is
                        # held as the box (`type_of` is the owned pointer); the handle, to box what the pass makes
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__r"), "view"),
                            "__rn",
                            builder.sequence(),
                            entry(
                                "named",
                                builder.if_only(
                                    builder.call_method(g, "boxed", builder.field(builder.use("__rn"), "handle")),
                                    builder.call_method(
                                        builder.call_method_no_argument(c, "boxes"),
                                        "put",
                                        builder.tuple(
                                            builder.field(builder.use("__ne"), "key"),
                                            builder.field(builder.use("__rn"), "handle"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        # each scope's state records: reading, the nets' values and the fixed ranges' positions; writing, the nets'
        # values and the serial nodes' segments (owned byte vecs, there from the start: a node appends to its own)
        builder.let("__bt", builder.call_method_no_argument(builder.call_method_no_argument(g, "bytes"), "type")),
        builder.foreach(
            builder.call_method_no_argument(c, "scopes"),
            "__se",
            builder.sequence(
                builder.let(
                    "__sl",
                    builder.call(builder.lower(builder.use("slots_of")), builder.field(builder.use("__se"), "value")),
                ),
                builder.let("__fm", builder.map_new(ck, builder.module_builder.eval_type())),
                builder.let("__wm", builder.map_new(ck, builder.module_builder.eval_type())),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__sl"), "nets"),
                    "__k",
                    builder.call_method(
                        builder.use("__fm"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "n", builder.use("__k")),
                            builder.call_method_no_argument(
                                builder.call_method(c, "info_by", builder.use("__k")), "opt"
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__sl"), "nets"),
                    "__k",
                    builder.call_method(
                        builder.use("__wm"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "n", builder.use("__k")),
                            builder.call_method_no_argument(
                                builder.call_method(c, "info_by", builder.use("__k")), "opt"
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__sl"), "ranges"),
                    "__k",
                    builder.call_method(
                        builder.use("__fm"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "p", builder.use("__k")),
                            builder.module_builder.as_(lib("usize"), builder.module_builder.eval_type()),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__sl"), "segs"),
                    "__k",
                    builder.call_method(
                        builder.use("__wm"),
                        "put",
                        builder.tuple(slot_key(builder, "s", builder.use("__k")), builder.use("__bt")),
                    ),
                ),
                builder.call_method(
                    builder.call_method_no_argument(c, "states"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("__se"), "key"), builder.call(lib("h_record"), builder.use("__fm"))
                    ),
                ),
                builder.call_method(
                    builder.call_method_no_argument(c, "wstates"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("__se"), "key"), builder.call(lib("h_record"), builder.use("__wm"))
                    ),
                ),
            ),
        ),
        # each node's id, a C string (what an error names)
        builder.foreach(
            builder.call_method_no_argument(c, "nodes"),
            "__nn",
            builder.call_method(
                builder.call_method_no_argument(c, "ids"),
                "put",
                builder.tuple(
                    builder.field(builder.use("__nn"), "key"),
                    builder.call(
                        lib("cstr_dep"),
                        builder.record(
                            entry(
                                "name",
                                builder.concatenate(
                                    builder.string("iby_node_"),
                                    builder.field(builder.field(builder.use("__nn"), "value"), "id"),
                                ),
                            ),
                            entry("text", builder.field(builder.field(builder.use("__nn"), "value"), "id")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let("btype", builder.call_method_no_argument(builder.call_method_no_argument(c, "bytes"), "type")),
        # a procedure's reader `{value, pos}` from the input (`__data`, `__end`) at `__pos0` and writer appending its
        # value to `__out0`, each taking the parameters after those (by name, a borrow of each value). A dependency
        # with a body compiles it at once, and a procedure's body calls procedures (itself included), so every
        # procedure is declared first (`h_func_declare`, the codec holding the dependency; declaring cannot fail) and
        # given its body after (`h_func_impl`, whose misuse is caught below).
        builder.sequence(
            builder.foreach(
                builder.field(builder.use("schema"), "procs"),
                "s",
                builder.sequence(
                    builder.let("rt", root_type(builder.use("s"))),
                    *res_type(builder.use("rt")),
                    builder.let("res_t", builder.call(lib("h_record"), builder.use("__rm"))),
                    builder.call_method(
                        builder.call_method_no_argument(c, "results"),
                        "put",
                        builder.tuple(key(builder, builder.field(builder.use("s"), "uid")), builder.use("res_t")),
                    ),
                    builder.let("pnames", builder.list_new(builder.module_builder.types_string())),
                    builder.let("ptypes", builder.list_new(builder.module_builder.eval_type())),
                    builder.foreach(
                        builder.field(builder.use("s"), "params"),
                        "pp",
                        builder.sequence(
                            builder.let(
                                "pnet", inarybay_call(builder, "net_of", builder.field(builder.use("pp"), "port"))
                            ),
                            builder.push(
                                builder.use("pnames"), root_name(builder, builder.field(builder.use("pnet"), "uid"))
                            ),
                            builder.push(builder.use("ptypes"), lend(builder.use("pnet"))),
                        ),
                    ),
                    builder.let(
                        "rnames",
                        builder.list_new(
                            builder.module_builder.types_string(),
                            builder.string("__data"),
                            builder.string("__end"),
                            builder.string("__pos0"),
                        ),
                    ),
                    builder.let(
                        "rtypes",
                        builder.list_new(
                            builder.module_builder.eval_type(),
                            builder.call(lib("ptr"), lib("u8")),
                            lib("usize"),
                            lib("usize"),
                        ),
                    ),
                    builder.let(
                        "wnames", builder.list_new(builder.module_builder.types_string(), builder.string("__iby_v"))
                    ),
                    builder.let(
                        "wtypes",
                        builder.list_new(
                            builder.module_builder.eval_type(),
                            lend(
                                inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", builder.use("s")))
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.use("pnames"),
                        "__pn",
                        builder.sequence(
                            builder.push(builder.use("rnames"), builder.use("__pn")),
                            builder.push(builder.use("wnames"), builder.use("__pn")),
                        ),
                    ),
                    builder.foreach(
                        builder.use("ptypes"),
                        "__pt",
                        builder.sequence(
                            builder.push(builder.use("rtypes"), builder.use("__pt")),
                            builder.push(builder.use("wtypes"), builder.use("__pt")),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method_no_argument(c, "preads"),
                        "put",
                        builder.tuple(
                            key(builder, builder.field(builder.use("s"), "uid")),
                            builder.call(
                                lib("h_func_declare"),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("iby_pread_"), builder.field(builder.use("s"), "id")
                                        ),
                                    ),
                                    entry("params", builder.use("rnames")),
                                    entry("ty", fn_throws_l(builder.use("rtypes"), builder.use("res_t"))),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method_no_argument(c, "pwrites"),
                        "put",
                        builder.tuple(
                            key(builder, builder.field(builder.use("s"), "uid")),
                            builder.call(
                                lib("h_func_declare"),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("iby_pwrite_"), builder.field(builder.use("s"), "id")
                                        ),
                                    ),
                                    entry("params", builder.use("wnames")),
                                    entry("ty", fn_throws_l(builder.use("wtypes"), builder.use("btype"))),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ),
        # the functions: a top level scope's reader `{value, pos}` from a borrowed byte slice and writer appending the
        # value to a byte vec; a procedure's reader and writer (parameters after those)
        builder.foreach(
            builder.field(builder.use("schema"), "tops"),
            "s",
            builder.sequence(
                builder.let("rt", root_type(builder.use("s"))),
                *res_type(builder.use("rt")),
                builder.let("res_t", builder.call(lib("h_record"), builder.use("__rm"))),
                builder.call_method(
                    builder.call_method_no_argument(c, "results"),
                    "put",
                    builder.tuple(key(builder, builder.field(builder.use("s"), "uid")), builder.use("res_t")),
                ),
                # the writer borrows the root (its type lent, as a procedure's root is): the value stays the caller's
                builder.let(
                    "wlent",
                    lend(inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", builder.use("s")))),
                ),
                builder.match_of(
                    builder.field(builder.use("s"), "config"),
                    "cfg",
                    builder.module_builder.panic(builder.string("inarybay-llvm: a top level scope without a config")),
                    entry(
                        "some",
                        builder.sequence(
                            builder.if_only(
                                builder.field(builder.use("cfg"), "read"),
                                builder.call_method(
                                    builder.call_method_no_argument(c, "readers"),
                                    "put",
                                    builder.tuple(
                                        builder.field(builder.use("cfg"), "prefix"),
                                        tm.function_dependency(
                                            builder,
                                            lib("h_func_dep"),
                                            builder.concatenate(
                                                builder.string("iby_read_"), builder.field(builder.use("cfg"), "prefix")
                                            ),
                                            ["__iby_src"],
                                            fn_throws([builder.lower(builder.use("src_t"))], builder.use("res_t")),
                                            _gen_body(builder, "gen_read_top", builder.use("__iby_src")),
                                        ),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("cfg"), "write"),
                                builder.call_method(
                                    builder.call_method_no_argument(c, "wvals"),
                                    "put",
                                    builder.tuple(builder.field(builder.use("cfg"), "prefix"), builder.use("wlent")),
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("cfg"), "write"),
                                builder.call_method(
                                    builder.call_method_no_argument(c, "writers"),
                                    "put",
                                    builder.tuple(
                                        builder.field(builder.use("cfg"), "prefix"),
                                        tm.function_dependency(
                                            builder,
                                            lib("h_func_dep"),
                                            builder.concatenate(
                                                builder.string("iby_write_"),
                                                builder.field(builder.use("cfg"), "prefix"),
                                            ),
                                            ["__iby_v"],
                                            fn_throws([builder.use("wlent")], builder.use("btype")),
                                            _gen_body(builder, "gen_write_top", builder.use("__iby_v")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.foreach(
                    builder.field(builder.use("schema"), "procs"),
                    "s",
                    builder.sequence(
                        builder.call(
                            lib("h_func_impl"),
                            builder.record(
                                entry("dep", builder.call_method(c, "pread", builder.use("s"))),
                                entry("body", _gen_body(builder, "gen_proc_read")),
                            ),
                        ),
                        builder.call(
                            lib("h_func_impl"),
                            builder.record(
                                entry("dep", builder.call_method(c, "pwrite", builder.use("s"))),
                                entry("body", _gen_body(builder, "gen_write_top", builder.use("__iby_v"))),
                            ),
                        ),
                    ),
                )
            ),
            ("__fe", errors_type(builder), fail_errors(builder, builder.use("__fe"))),
            None,
        ),
        builder.return_(c),
    )
    tm.set_function(
        builder,
        top,
        "inarybay_llvm",
        "build_h",
        builder.record(
            entry("xx", tm.xx_type(builder)),
            entry("loc", tm.loc_type(builder)),
            entry("schema", T("schema")),
            entry("graph", builder.field(builder.use("tml"), "graph", "type")),
        ),
        builder.field(builder.use("codec"), "type"),
        body_,
        declare=False,
        fails=True,
    )


def scopes(builder, top):
    """`gen_init((codec, scope, write))`: the scope's fresh state (every option none, positions 0; writing, a fixed
    range's segment its zeroed buffer, there from the start: a nested scope's node may write into it first);
    `gen_scope((codec, scope, pass))`: the scope's block: its state bound, its nodes' code, and its value (reading:
    the root, taken out of its slot; writing: the scope's output buffer, both phases run into it)."""
    ck = builder.module_builder.types_constkey()
    er = lambda cv: builder.eresult_ok(builder.module_builder.types_code_value(), cv)  # noqa: E731
    put = lambda k, cv: builder.call_method(builder.use("fields"), "put", builder.tuple(k, er(cv)))  # noqa: E731
    cf_impl(
        builder,
        top,
        "gen_init",
        body(
            builder,
            *arguments(builder, "gen_init", [("codec", codec_spec(builder)), ("scope", "scope"), ("write", "bool")]),
            builder.let(
                "fields",
                builder.map_new(
                    ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
                ),
            ),
            builder.let("sl", builder.call(builder.lower(builder.use("slots_of")), builder.use("scope"))),
            builder.foreach(
                builder.call_method_no_argument(builder.use("sl"), "nets"),
                "__k",
                builder.sequence(
                    builder.let(
                        "none",
                        builder.call_method_no_argument(
                            builder.call_method(builder.use("codec"), "info_by", builder.use("__k")), "none"
                        ),
                    ),
                    put(
                        slot_key(builder, "n", builder.use("__k")),
                        snippet(builder, builder.call(lower_use(builder, "none"), builder.tuple())),
                    ),
                ),
            ),
            *bytes_lets(builder),
            builder.if_else(
                builder.use("write"),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("sl"), "segs"),
                    "__k",
                    builder.sequence(
                        builder.let("__n", builder.call_method(builder.use("codec"), "node_by", builder.use("__k"))),
                        builder.let("__len", builder.record(entry("v", builder.int_of(0)))),
                        builder.match_of(
                            builder.field(builder.use("__n"), "kind"),
                            "__nk",
                            builder.sequence(),
                            entry(
                                "fixed_range",
                                builder.module_builder.set(
                                    builder.field(builder.use("__len"), "v"), builder.field(builder.use("__nk"), "len")
                                ),
                            ),
                        ),
                        builder.let("len", builder.field(builder.use("__len"), "v")),
                        put(
                            slot_key(builder, "s", builder.use("__k")),
                            snippet(
                                builder,
                                _zeroed_bytes(builder, usize(builder, lower_use(builder, "len"))),
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("sl"), "ranges"),
                    "__k",
                    put(
                        slot_key(builder, "p", builder.use("__k")), snippet(builder, usize(builder, builder.number(0)))
                    ),
                ),
            ),
            return_code(
                builder,
                unwrap_code_value_method(
                    builder,
                    tm.cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.if_else(
                            builder.use("write"),
                            builder.call_method(builder.use("codec"), "wstate", builder.use("scope")),
                            builder.call_method(builder.use("codec"), "state", builder.use("scope")),
                        ),
                        record_target(builder, builder.use("fields")),
                    ),
                ),
            ),
        ),
    )
    _scope_fns(builder, top)
    # gen_nodes((codec, scope, pass)): the scope's nodes' code in the pass's order (the stream phase: the serial
    # nodes in stream order)
    cf_impl(
        builder,
        top,
        "gen_nodes",
        body(
            builder,
            *arguments(builder, "gen_nodes", [("codec", codec_spec(builder)), ("scope", "scope"), ("pass", "int")]),
            builder.let("codes", builder.list_new(tm.code_type(builder))),
            builder.let(
                "ns",
                builder.if_else(
                    builder.equal(builder.use("pass"), builder.int_of(STREAM)),
                    builder.field(builder.use("scope"), "serial_nodes"),
                    inarybay_call(
                        builder,
                        "order",
                        builder.use("scope"),
                        builder.equal(builder.use("pass"), builder.int_of(WRITE)),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("ns"),
                "n",
                push_code(
                    builder,
                    "codes",
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "gen_node",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "n"),
                            lower_use(builder, "pass"),
                        ),
                    ),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )


def _scope_fns(builder, top):
    """`gen_scope((codec, scope, write))`; `gen_scope_stop((codec, scope, port))`, reading: after the nodes, the
    value of `port` (an array element's `stop`) set to the binding the caller made (`stop_key`);
    `gen_scope_tag((codec, scope, port, outer, tag))`, writing: after the value phase, the value of `port` (a default
    variant's tag) assigned to the enum's `tag` port of the scope `outer` (an owned copy of bytes or text)."""
    seeks = inarybay_call(builder, "needs_seek", builder.use("scope"))
    lets = [
        builder.let("stk", state_key(builder, builder.field(builder.use("scope"), "uid"))),
        *bytes_lets(builder),
        builder.let("fixups", and_(builder, inarybay_call(builder, "is_stream_root", builder.use("scope")), seeks)),
    ]

    def init(write):
        return builder.let(
            "init",
            snippet(
                builder,
                constant_call(
                    builder,
                    "gen_init",
                    lower_use(builder, "codec"),
                    lower_key(builder, "scope"),
                    builder.boolean(write),
                ),
            ),
        )

    def read_code(tail):
        return [
            init(False),
            builder.let("rp", inarybay_call(builder, "root_port", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__sc",
                        builder.sequence(
                            builder.let("__start", builder.use("__pos")),
                            builder.module_builder.bind_key(
                                lower_use(builder, "stk"), graft(builder, builder.use("init"))
                            ),
                            constant_call(
                                builder,
                                "gen_nodes",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                builder.number(READ),
                            ),
                            *tail,
                            builder.module_builder.return_to(
                                "__sc",
                                constant_call(
                                    builder,
                                    "gen_take",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "rp"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def write_code(tail, fixups, root_assign):
        fx = [builder.let("__fx", bytes_new(builder))] if fixups else []
        apply = []
        if fixups:
            apply = [
                builder.let(
                    "__fl",
                    RT(
                        builder,
                        "iby_fixups_len",
                        builder.module_builder.field(builder.use("__fx"), M(builder, "vec_data_key")),
                        builder.field(builder.use("__fx"), "len"),
                        builder.field(builder.use("__out"), "len"),
                    ),
                ),
                builder.call(builder.field(builder.use("__out"), "zeroed"), builder.use("__fl")),
                RT(
                    builder,
                    "iby_fixups_apply",
                    builder.module_builder.field(builder.use("__out"), M(builder, "vec_data_key")),
                    builder.use("__fl"),
                    builder.module_builder.field(builder.use("__fx"), M(builder, "vec_data_key")),
                    builder.field(builder.use("__fx"), "len"),
                ),
            ]
        return return_code(
            builder,
            snippet(
                builder,
                builder.module_builder.labeled(
                    "__sc",
                    builder.sequence(
                        builder.let("__out", bytes_new(builder)),
                        *fx,
                        builder.module_builder.bind_key(lower_use(builder, "stk"), graft(builder, builder.use("init"))),
                        *root_assign,
                        constant_call(
                            builder,
                            "gen_nodes",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.number(WRITE),
                        ),
                        *tail,
                        constant_call(
                            builder,
                            "gen_nodes",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.number(STREAM),
                        ),
                        *apply,
                        builder.module_builder.return_to("__sc", taken(builder, builder.use("__out"), "btype")),
                    ),
                ),
            ),
        )

    def writing(tail):
        # A root held in a range (a fixed range's bytes or bits as the scope's root) is not a binding the nodes
        # read: its value (`gen_named`) is assigned into the range before the nodes write.
        root_assign = [
            constant_call(
                builder,
                "gen_assign",
                lower_use(builder, "codec"),
                lower_key(builder, "scope"),
                lower_key(builder, "rp"),
                constant_call(
                    builder,
                    "gen_named",
                    lower_use(builder, "codec"),
                    lower_key(builder, "scope"),
                    lower_key(builder, "rp"),
                ),
                builder.boolean(True),
            )
        ]

        def code(ra):
            return builder.if_else(builder.use("fixups"), write_code(tail, True, ra), write_code(tail, False, ra))

        return builder.sequence(
            init(True),
            builder.let("rp", inarybay_call(builder, "root_port", builder.use("scope"))),
            builder.match_of(
                builder.field(inarybay_call(builder, "net_of", builder.use("rp")), "store"),
                "__rs",
                None,
                entry("var", code([])),
                entry("slice", code(root_assign)),
                entry("bits", code(root_assign)),
            ),
        )

    cf_impl(
        builder,
        top,
        "gen_scope",
        body(
            builder,
            *arguments(builder, "gen_scope", [("codec", codec_spec(builder)), ("scope", "scope"), ("write", "bool")]),
            *lets,
            builder.if_else(builder.use("write"), writing([]), builder.sequence(*read_code([]))),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_scope_stop",
        body(
            builder,
            *arguments(
                builder, "gen_scope_stop", [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port")]
            ),
            *lets,
            builder.let("sk", stop_key(builder, builder.field(builder.use("port"), "uid"))),
            *read_code(
                [
                    builder.module_builder.set(
                        builder.module_builder.scope_use_key(lower_use(builder, "sk")),
                        constant_call(
                            builder,
                            "gen_val",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "port"),
                            builder.boolean(False),
                        ),
                    )
                ]
            ),
        ),
    )
    tag_val = constant_call(
        builder,
        "gen_val",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "port"),
        builder.boolean(True),
    )
    assign = lambda v: constant_call(  # noqa: E731
        builder,
        "gen_assign",
        lower_use(builder, "codec"),
        lower_key(builder, "outer"),
        lower_key(builder, "tag"),
        v,
        builder.boolean(True),
    )
    cf_impl(
        builder,
        top,
        "gen_scope_tag",
        body(
            builder,
            *arguments(
                builder,
                "gen_scope_tag",
                [
                    ("codec", codec_spec(builder)),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("outer", "scope"),
                    ("tag", "port"),
                ],
            ),
            *lets,
            builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
            builder.if_else(
                is_byte_vec(builder, builder.use("net")),
                writing(
                    [
                        *copy_bytes(
                            builder,
                            "__tv",
                            builder.module_builder.field(tag_val, M(builder, "vec_data_key")),
                            builder.field(tag_val, "len"),
                        ),
                        assign(builder.use("__tv")),
                    ]
                ),
                writing([builder.let("__tv", tag_val), assign(builder.use("__tv"))]),
            ),
        ),
    )


def stop_key(builder, uid):
    """The name of the binding an array's loop reads an element's `stop` from, by the port's uid, in a host body."""
    return key(
        builder,
        builder.concatenate(
            builder.string("__iby_stop"), builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))
        ),
    )


def is_byte_vec(builder, net):
    """Host: whether the net's values are bytes or text (byte vecs: an owned copy is made where one is stored)."""
    return builder.match_of(
        builder.call_method_no_argument(
            inarybay_call(
                builder, "ptype_ref", builder.call_method(builder.field(net, "type"), "get", builder.int_of(0))
            ),
            "view",
        ),
        "__bv",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        entry("bytes", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
        entry("string", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
    )


def lend_of(builder, ref_expr, type_expr, bytes_info, info_call):
    """Host: the type a value of the ref `ref_expr` (its type `type_expr`) is lent as, where code binds or passes it
    without taking it: bytes and text, lists, options and maps as their borrow types (`bytes_info` the graph's byte
    vec info, `info_call(name, ref)` themodel-llvm's `list_of`/`option_of`/`map_of` info); a struct or union holding
    owned values (it drops) as lifetimes.atz's shared borrow of it (`lifetimes.ref`: fields and payloads read through
    it); any other value as itself (a copy)."""
    lent = lambda x: builder.module_builder.return_to("__ld", x)  # noqa: E731
    return builder.module_builder.labeled(
        "__ld",
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(ref_expr, "view"),
                "__lv",
                builder.sequence(),
                entry("bytes", lent(builder.call_method_no_argument(bytes_info, "ref"))),
                entry("string", lent(builder.call_method_no_argument(bytes_info, "ref"))),
                *[
                    entry(kind, lent(builder.call_method_no_argument(info_call(kind + "_of", ref_expr), "ref")))
                    for kind in ["list", "option", "map"]
                ],
            ),
            builder.if_only(
                builder.field(
                    builder.call(
                        builder.module_builder.eval_aspect_lookup(),
                        builder.tuple(type_expr, builder.lower(builder.use("drop_i")), xx(builder)),
                    ),
                    "is_some",
                ),
                lent(
                    host_call_record(
                        builder, "c_ref", entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", type_expr)
                    )
                ),
            ),
            lent(type_expr),
        ),
    )


def assign_does(builder, port_var, write):
    """Host lets binding `adoes`: whether `gen_assign` of the port in the pass makes any code (a store, or a check of
    the stored value), so a caller evaluates the value only then: a reference evaluated and never consumed keeps a
    reservation on its root."""
    return [
        builder.let("net", inarybay_call(builder, "net_of", builder.use(port_var))),
        builder.let(
            "amode",
            inarybay_call(
                builder,
                "assign_mode",
                builder.use(port_var),
                builder.module_builder.as_(builder.boolean(write), builder.module_builder.types_bool()),
            ),
        ),
        *_structural(builder, write),
        builder.let(
            "avar",
            builder.match_of(
                builder.field(builder.use("net"), "store"),
                "__as",
                builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                entry("var", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
            ),
        ),
        builder.let(
            "adoes",
            builder.if_else(
                builder.equal(builder.use("amode"), builder.int_of(2)),
                builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                and_(
                    builder,
                    builder.equal(builder.use("amode"), builder.int_of(1)),
                    builder.if_else(
                        builder.use("avar"),
                        builder.equal(builder.use("wkind"), builder.int_of(0)),
                        builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    ),
                ),
            ),
        ),
    ]


def and_(builder, x, y):
    return builder.if_else(
        x, y, builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
    )


def bytes_lets(builder):
    """Host lets in a constant function (`codec` bound): the byte vec's constructor `bnew` (`bytes_new`) and type
    `btype`."""
    return [
        builder.let(
            "bnew",
            builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "new"),
        ),
        builder.let(
            "btype",
            builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "type"),
        ),
    ]


def taken(builder, value, type_var):
    """In a snippet: `value` (a binding) taken as the type bound as `type_var`: an owned binding moves out (a labeled
    block's or match arm's value is not taken by itself: the binding would drop as the block or arm ends); a plain
    value is itself."""
    return builder.module_builder.as_(value, lower_use(builder, type_var))


def _zeroed_bytes(builder, n_expr):
    """In a snippet: a new owned byte vec of `n_expr` zero bytes (none: empty)."""
    return builder.module_builder.labeled(
        "__zb",
        builder.sequence(
            builder.let("__b", bytes_new(builder)),
            builder.call(builder.field(builder.use("__b"), "zeroed"), n_expr),
            builder.module_builder.return_to(
                "__zb", builder.call(builder.field(builder.use("__b"), "move"), builder.tuple())
            ),
        ),
    )


def _structural(builder, write):
    """Host: whether the pass yields the value of `net` through a structure rather than storing it (`wkind`: 0 no,
    1 a binding named by the net, `root_key`, 2 an object's field): writing, its winning producer is a scope's root
    or a procedure's parameter (1) or an object's field (2, the field of the object's value); reading, a procedure's
    parameter (1). Binds `wsrc` to that producer."""
    arms = [entry("param", builder.module_builder.set(builder.field(builder.use("wk"), "v"), builder.int_of(1)))]
    if write:
        arms += [
            entry("root", builder.module_builder.set(builder.field(builder.use("wk"), "v"), builder.int_of(1))),
            entry("object", builder.module_builder.set(builder.field(builder.use("wk"), "v"), builder.int_of(2))),
        ]
    return [
        builder.let(
            "ws",
            inarybay_call(
                builder,
                "writers",
                builder.use("net"),
                builder.module_builder.as_(builder.boolean(write), builder.module_builder.types_bool()),
            ),
        ),
        builder.let("wk", builder.record(entry("v", builder.int_of(0)))),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("ws"), "len"), builder.int_of(0))),
            builder.sequence(
                builder.let("wsrc", builder.call_method(builder.use("ws"), "get", builder.int_of(0))),
                builder.match_of(
                    builder.field(builder.field(builder.use("wsrc"), "node"), "kind"), "__wk", builder.sequence(), *arms
                ),
            ),
        ),
        builder.let("wkind", builder.field(builder.use("wk"), "v")),
    ]


def values(builder, top):
    """`gen_val((codec, scope, port, write))`: a port's value, read where the code is (a borrow of a stored value: the
    value stays in its slot; a fixed range's bytes copied, its bits as the int carrying them); `gen_named((codec,
    scope, port))`, writing: the port's value where a binding yields it (a nested scope's root through its parent's
    port or array element, else the binding named by the net: the writer's value, a match's payload, a procedure's
    parameter); `gen_take((codec,
    scope, port))`: reading, the value moved out of its slot (what holds it: an object's field, a scope's root, a
    variant's payload, a list's element); `gen_assign((codec, scope, port, value, write))`: `value` stored as the
    port's value when the port produces it in the pass (nothing when a higher priority producer wins or a structure
    yields it, a check of the stored value for a derived producer that lost); `gen_eq((codec, net, a, b))` the
    comparison of two values of the net's type. Taking a procedure's parameter, comparing values of a type with no
    comparison and reading a net after its value was taken are the schema's errors (the constant function's)."""
    prelude = [
        builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
        builder.let(
            "nid",
            builder.call_method(
                builder.use("codec"),
                "id_by",
                key(builder, builder.field(builder.field(builder.use("port"), "node"), "uid")),
            ),
        ),
        builder.let("owner", inarybay_call(builder, "owner", builder.use("net"))),
        builder.let("stk", state_key(builder, builder.field(builder.use("owner"), "uid"))),
        builder.let("slk", slot_key(builder, "n", builder.field(builder.use("net"), "uid"))),
        # whether a holder of the net's value stores it as a box (the graph boxes its named type): writing, the value
        # read out of its holder (a field of the parent's value, an element of the array's) is read through the box
        builder.let(
            "bxd",
            builder.call_method(
                builder.call_method_no_argument(builder.use("codec"), "boxes"),
                "has",
                key(builder, builder.field(builder.use("net"), "uid")),
            ),
        ),
    ]

    def seg_lets(sv):
        """Host lets for a range-held net (`sv` its store's payload): the segment's state key `sgk`, its position key
        `spk` and segment key `ssk`."""
        return [
            builder.let("seg", builder.field(sv, "seg")),
            builder.let("sgk", state_key(builder, builder.field(builder.field(builder.use("seg"), "scope"), "uid"))),
            builder.let("spk", slot_key(builder, "p", builder.field(builder.use("seg"), "uid"))),
            builder.let("ssk", slot_key(builder, "s", builder.field(builder.use("seg"), "uid"))),
        ]

    def at_seg(write, use):
        """In a snippet: `use(ptr)` (a snippet expression over the pointer to the segment's first byte: reading, in
        the input; writing, its buffer, a field of the writing state)."""
        if write:
            return use(
                builder.module_builder.field(field(builder, state(builder, "sgk"), "ssk"), M(builder, "vec_data_key"))
            )
        return use(
            builder.module_builder.operator_add(builder.use("__data"), field(builder, state(builder, "sgk"), "spk"))
        )

    def held(place, raw):
        """In a snippet: the payload of the option at `place` (a state's slot) left in it: a plain value copied; a
        value that drops (`raw`) matched through the option's borrow (`ref`, a borrow of the slot): the payload comes
        out as a reference derived from the borrow, in place (its leaves the slot's places, collections/tagged.py's
        `payload_of` through the borrow's union aspect), so a union payload is matched and a struct's fields are read
        through it, nothing moving. Each slot is assigned once, before every read of it, the state outliving the
        reads: a net read after a structure took its value is the schema's error (`var_val`)."""
        if not raw:
            return builder.match_of(
                place, "__bw", None, entry("some", builder.use("__bw")), entry("none", trap(builder))
            )
        return builder.match_of(
            builder.module_builder.as_(place, lower_use(builder, "ref")),
            "__hx",
            None,
            entry("some", builder.use("__hx")),
            entry("none", trap(builder)),
        )

    info = [
        builder.let("ni", builder.call_method(builder.use("codec"), "info", builder.use("net"))),
        builder.let("ref", builder.call_method_no_argument(builder.use("ni"), "ref")),
        builder.let("vty", builder.call_method_no_argument(builder.use("ni"), "type")),
        builder.let("some", builder.call_method_no_argument(builder.use("ni"), "some")),
        builder.let("lent", builder.call_method_no_argument(builder.use("ni"), "lent")),
        *bytes_lets(builder),
    ]

    def slice_val(write):
        return [
            builder.let("start", builder.field(builder.use("__s"), "start")),
            builder.let("len", builder.field(builder.use("__s"), "len")),
            return_code(
                builder,
                snippet(
                    builder,
                    at_seg(
                        write,
                        lambda ptr: builder.module_builder.labeled(
                            "__sv",
                            builder.sequence(
                                *copy_bytes(
                                    builder,
                                    "__cb",
                                    builder.module_builder.operator_add(ptr, lower_use(builder, "start")),
                                    usize(builder, lower_use(builder, "len")),
                                ),
                                builder.module_builder.return_to("__sv", taken(builder, builder.use("__cb"), "btype")),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def bits_val(write):
        return [
            builder.let("sb", builder.field(builder.use("__s"), "start_bit")),
            builder.let("nb", builder.field(builder.use("__s"), "bits")),
            builder.let("msb", builder.field(builder.use("__s"), "msb")),
            return_code(
                builder,
                snippet(
                    builder,
                    at_seg(
                        write,
                        lambda ptr: wrap(
                            builder,
                            RT(
                                builder,
                                "iby_bits_get",
                                ptr,
                                usize(builder, lower_use(builder, "sb")),
                                usize(builder, lower_use(builder, "nb")),
                                builder.module_builder.as_(lower_use(builder, "msb"), M(builder, "t_i1")),
                            ),
                            lower_use(builder, "vty"),
                        ),
                    ),
                ),
            ),
        ]

    def rc(mk):
        """The value `mk()` (a snippet, made once per use), read out of its holder, as the result: a boxed net's
        through its box (the box's one element, in place: a borrow of the box reads as a borrow of the value)."""
        return builder.sequence(
            builder.if_only(
                builder.use("bxd"),
                return_code(builder, snippet(builder, builder.call(builder.field(mk(), "get"), builder.tuple()))),
            ),
            return_code(builder, snippet(builder, mk())),
        )

    def named_val():
        """Host statements, writing: the value of `net` where a binding yields it: a nested scope's root is its
        parent's port value (a sized, captured, positioned or scanned region's) or an element of an array's value
        (`relem`: its scope, port and the index's binding name); else a binding by name (`rk`: the writer's value, a
        match's payload, a procedure's parameter)."""
        rget = lambda m: builder.call_method(
            builder.call_method_no_argument(builder.use("codec"), m), "get", builder.use("nk")
        )  # noqa: E731
        return [
            builder.let("nk", key(builder, builder.field(builder.use("net"), "uid"))),
            builder.let("rk", root_key(builder, builder.field(builder.use("net"), "uid"))),
            builder.if_only(
                builder.call_method(
                    builder.call_method_no_argument(builder.use("codec"), "rport"), "has", builder.use("nk")
                ),
                builder.sequence(
                    builder.let("rsrc", rget("rport")),
                    builder.let("rsc", builder.call_method(builder.use("rsrc"), "get", builder.int_of(0))),
                    builder.let("rpt", builder.call_method(builder.use("rsrc"), "get", builder.int_of(1))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_val",
                                lower_use(builder, "codec"),
                                lower_use(builder, "rsc"),
                                lower_use(builder, "rpt"),
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.call_method(
                    builder.call_method_no_argument(builder.use("codec"), "relem"), "has", builder.use("nk")
                ),
                builder.sequence(
                    builder.let("rsrc", rget("relem")),
                    builder.let("rsc", builder.call_method(builder.use("rsrc"), "get", builder.int_of(0))),
                    builder.let("rpt", builder.call_method(builder.use("rsrc"), "get", builder.int_of(1))),
                    builder.let("rai", builder.call_method(builder.use("rsrc"), "get", builder.int_of(2))),
                    rc(
                        lambda: builder.call(
                            builder.field(
                                constant_call(
                                    builder,
                                    "gen_val",
                                    lower_use(builder, "codec"),
                                    lower_use(builder, "rsc"),
                                    lower_use(builder, "rpt"),
                                    builder.boolean(True),
                                ),
                                "at",
                            ),
                            builder.module_builder.scope_use_key(lower_use(builder, "rai")),
                        )
                    ),
                ),
            ),
            return_code(builder, snippet(builder, builder.module_builder.scope_use_key(lower_use(builder, "rk")))),
        ]

    def var_val(write):
        stored = builder.if_else(
            builder.field(
                builder.call(
                    builder.module_builder.eval_aspect_lookup(),
                    builder.tuple(builder.use("vty"), builder.lower(builder.use("drop_i")), xx(builder)),
                ),
                "is_some",
            ),
            return_code(builder, snippet(builder, held(field(builder, state(builder), "slk"), True))),
            return_code(builder, snippet(builder, held(field(builder, state(builder), "slk"), False))),
        )
        if not write:
            return builder.sequence(
                builder.if_only(
                    builder.call_method(
                        builder.call_method_no_argument(builder.use("codec"), "taken"),
                        "has",
                        key(builder, builder.field(builder.use("net"), "uid")),
                    ),
                    fail_return(builder)(
                        builder.concatenate(
                            builder.string("inarybay-llvm: the value of net "),
                            inarybay_call(builder, "net_describe", builder.use("net")),
                            builder.string(" is read after a structure took it"),
                        )
                    ),
                ),
                *_structural(builder, False),
                builder.if_only(
                    builder.equal(builder.use("wkind"), builder.int_of(1)),
                    return_code(
                        builder, snippet(builder, builder.module_builder.scope_use_key(lower_use(builder, "rk")))
                    ),
                ),
                stored,
            )
        return builder.sequence(
            *_structural(builder, True),
            # a binding yields the value (`gen_named`)
            builder.if_only(
                builder.equal(builder.use("wkind"), builder.int_of(1)),
                return_code(
                    builder,
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "gen_named",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "port"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("wkind"), builder.int_of(2)),
                builder.sequence(
                    # the object's field: its value is the object's value's field
                    builder.let("wsrc", builder.call_method(builder.use("ws"), "get", builder.int_of(0))),
                    builder.let(
                        "ofp",
                        inarybay_call(
                            builder, "port_named", builder.field(builder.use("wsrc"), "node"), builder.string("output")
                        ),
                    ),
                    builder.let(
                        "fname",
                        builder.record(
                            entry(
                                "v",
                                builder.module_builder.as_(builder.string(""), builder.module_builder.types_string()),
                            )
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.field(builder.use("wsrc"), "node"), "fields"),
                        "__of",
                        builder.if_only(
                            builder.equal(
                                builder.field(builder.field(builder.use("__of"), "port"), "uid"),
                                builder.field(builder.use("wsrc"), "uid"),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("fname"), "v"),
                                builder.call_method_no_argument(builder.field(builder.use("__of"), "field"), "name"),
                            ),
                        ),
                    ),
                    builder.let("fk", key(builder, builder.field(builder.use("fname"), "v"))),
                    rc(
                        lambda: builder.module_builder.field(
                            constant_call(
                                builder,
                                "gen_val",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "ofp"),
                                builder.boolean(True),
                            ),
                            lower_use(builder, "fk"),
                        )
                    ),
                ),
            ),
            stored,
        )

    def val_body(write):
        return builder.match_of(
            builder.field(builder.use("net"), "store"),
            "__s",
            None,
            entry(
                "var",
                builder.sequence(
                    builder.let("rk", root_key(builder, builder.field(builder.use("net"), "uid"))), var_val(write)
                ),
            ),
            entry("slice", builder.sequence(*seg_lets(builder.use("__s")), *slice_val(write))),
            entry("bits", builder.sequence(*seg_lets(builder.use("__s")), *bits_val(write))),
        )

    cf_impl(
        builder,
        top,
        "gen_val",
        body(
            builder,
            *arguments(
                builder,
                "gen_val",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port"), ("write", "bool")],
            ),
            *prelude,
            *info,
            builder.if_else(builder.use("write"), val_body(True), val_body(False)),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_named",
        body(
            builder,
            *arguments(builder, "gen_named", [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *named_val(),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_take",
        body(
            builder,
            *arguments(builder, "gen_take", [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *info,
            builder.match_of(
                builder.field(builder.use("net"), "store"),
                "__s",
                None,
                entry(
                    "var",
                    builder.sequence(
                        *_structural(builder, False),
                        builder.if_only(
                            builder.equal(builder.use("wkind"), builder.int_of(1)),
                            fail_return(builder)(
                                builder.concatenate(
                                    builder.string(
                                        "inarybay-llvm: a procedure's parameter can't be taken into a structure (net "
                                    ),
                                    inarybay_call(builder, "net_describe", builder.use("net")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.call_method_no_argument(builder.use("codec"), "taken"),
                            "put",
                            builder.tuple(
                                key(builder, builder.field(builder.use("net"), "uid")),
                                builder.module_builder.as_(builder.int_of(1), builder.module_builder.types_int_box()),
                            ),
                        ),
                        # a value that drops moves out of its slot (the slot's `move()`: the field moves out of
                        # the state, the match then moves the payload out); a plain one is copied
                        builder.if_else(
                            builder.field(
                                builder.call(
                                    builder.module_builder.eval_aspect_lookup(),
                                    builder.tuple(
                                        builder.use("vty"), builder.lower(builder.use("drop_i")), xx(builder)
                                    ),
                                ),
                                "is_some",
                            ),
                            return_code(
                                builder,
                                snippet(
                                    builder,
                                    builder.match_of(
                                        builder.call(
                                            builder.field(field(builder, state(builder), "slk"), "move"),
                                            builder.tuple(),
                                        ),
                                        "__tk",
                                        None,
                                        entry("some", taken(builder, builder.use("__tk"), "vty")),
                                        entry("none", trap(builder)),
                                    ),
                                ),
                            ),
                            return_code(
                                builder,
                                snippet(
                                    builder,
                                    builder.match_of(
                                        field(builder, state(builder), "slk"),
                                        "__tk",
                                        None,
                                        entry("some", taken(builder, builder.use("__tk"), "vty")),
                                        entry("none", trap(builder)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("slice", builder.sequence(*seg_lets(builder.use("__s")), *slice_val(False))),
                entry("bits", builder.sequence(*seg_lets(builder.use("__s")), *bits_val(False))),
            ),
        ),
    )
    value = graft(builder, builder.use("value"))

    def store_var(write):
        stored = return_code(
            builder,
            snippet(
                builder,
                builder.module_builder.set(
                    field(builder, state(builder), "slk"), builder.call(lower_use(builder, "some"), value)
                ),
            ),
        )
        return builder.sequence(
            *_structural(builder, write),
            builder.if_only(
                builder.not_(builder.equal(builder.use("wkind"), builder.int_of(0))),
                return_code(builder, snippet(builder, builder.sequence())),
            ),
            stored,
        )

    assign = lambda write: builder.match_of(  # noqa: E731
        builder.field(builder.use("net"), "store"),
        "__s",
        None,
        entry("var", store_var(write)),
        entry(
            "slice",
            builder.sequence(
                *seg_lets(builder.use("__s")),
                builder.let("start", builder.field(builder.use("__s"), "start")),
                builder.let("len", builder.field(builder.use("__s"), "len")),
                # writing into the segment's buffer; reading, the range's bytes are where they are
                (
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                # the value's code runs once: lent (bound as the net's borrow type, held where it
                                # is: an owned field stays in place), then read through the binding
                                builder.let("__sv", builder.module_builder.as_(value, lower_use(builder, "lent"))),
                                builder.if_only(
                                    builder.not_(
                                        builder.equal(
                                            builder.field(builder.use("__sv"), "len"), lower_use(builder, "len")
                                        )
                                    ),
                                    throw(
                                        builder,
                                        "length",
                                        [
                                            ("len", builder.field(builder.use("__sv"), "len")),
                                            ("expected", usize(builder, lower_use(builder, "len"))),
                                        ],
                                    ),
                                ),
                                at_seg(
                                    True,
                                    lambda ptr: RT(
                                        builder,
                                        "iby_copy",
                                        builder.module_builder.operator_add(ptr, lower_use(builder, "start")),
                                        builder.module_builder.field(builder.use("__sv"), M(builder, "vec_data_key")),
                                        usize(builder, lower_use(builder, "len")),
                                    ),
                                ),
                            ),
                        ),
                    )
                    if write
                    else return_code(builder, snippet(builder, builder.sequence()))
                ),
            ),
        ),
        entry(
            "bits",
            builder.sequence(
                *seg_lets(builder.use("__s")),
                builder.let("sb", builder.field(builder.use("__s"), "start_bit")),
                builder.let("nb", builder.field(builder.use("__s"), "bits")),
                builder.let("msb", builder.field(builder.use("__s"), "msb")),
                (
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__av", wrap(builder, value, M(builder, "t_u64"))),
                                builder.if_only(
                                    builder.not_(
                                        RT(
                                            builder,
                                            "iby_fits",
                                            wrap(builder, builder.use("__av"), M(builder, "t_i64")),
                                            i32(builder, lower_use(builder, "nb")),
                                            builder.module_builder.as_(builder.boolean(False), M(builder, "t_i1")),
                                        )
                                    ),
                                    throw(
                                        builder,
                                        "range",
                                        [
                                            ("value", wrap(builder, builder.use("__av"), M(builder, "t_i64"))),
                                            ("bits", i32(builder, lower_use(builder, "nb"))),
                                        ],
                                    ),
                                ),
                                at_seg(
                                    True,
                                    lambda ptr: RT(
                                        builder,
                                        "iby_bits_set",
                                        ptr,
                                        usize(builder, lower_use(builder, "sb")),
                                        usize(builder, lower_use(builder, "nb")),
                                        builder.module_builder.as_(lower_use(builder, "msb"), M(builder, "t_i1")),
                                        builder.use("__av"),
                                    ),
                                ),
                            ),
                        ),
                    )
                    if write
                    else return_code(builder, snippet(builder, builder.sequence()))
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
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            *info,
            builder.let("mode", inarybay_call(builder, "assign_mode", builder.use("port"), builder.use("write"))),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(0)),
                return_code(builder, snippet(builder, builder.sequence())),
            ),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(1)),
                builder.if_else(builder.use("write"), assign(True), assign(False)),
            ),
            # a derived producer that lost: its value must agree with the stored one
            builder.let("netk", key(builder, builder.field(builder.use("net"), "uid"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.if_only(
                        builder.not_(
                            constant_call(
                                builder,
                                "gen_eq",
                                lower_use(builder, "codec"),
                                lower_use(builder, "netk"),
                                constant_call(
                                    builder,
                                    "gen_val",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "port"),
                                    lower_use(builder, "write"),
                                ),
                                value,
                            )
                        ),
                        throw(builder, "inconsistent"),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_eq",
        body(
            builder,
            *arguments(builder, "gen_eq", [("codec", codec_spec(builder)), ("net", "net"), ("x", None), ("y", None)]),
            builder.let(
                "ref",
                inarybay_call(
                    builder,
                    "ptype_ref",
                    builder.call_method(builder.field(builder.use("net"), "type"), "get", builder.int_of(0)),
                ),
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__rv",
                fail_return(builder)(
                    builder.concatenate(
                        builder.string("inarybay-llvm: values of "),
                        builder.call(builder.lower(builder.field(builder.use("tm"), "ref_text")), builder.use("ref")),
                        builder.string(" can't be compared (net "),
                        inarybay_call(builder, "net_describe", builder.use("net")),
                        builder.string(")"),
                    ),
                ),
                *[
                    entry(
                        tag,
                        return_code(
                            builder,
                            snippet(
                                builder,
                                RT(
                                    builder,
                                    "iby_bytes_eq",
                                    builder.module_builder.field(
                                        graft(builder, builder.use("x")), M(builder, "vec_data_key")
                                    ),
                                    builder.field(graft(builder, builder.use("x")), "len"),
                                    builder.module_builder.field(
                                        graft(builder, builder.use("y")), M(builder, "vec_data_key")
                                    ),
                                    builder.field(graft(builder, builder.use("y")), "len"),
                                ),
                            ),
                        ),
                    )
                    for tag in ["bytes", "string"]
                ],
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
                    for tag in ["int", "bool", "float"]
                ],
            ),
        ),
    )


def tops(builder, top):
    """`gen_read_top((codec, scope, src))`: a top level scope's reader body: the input the bytes the borrowed byte
    slice `src` views (read in place), the scope read from its start, `{value, pos}` its value and where it ended;
    `gen_write_top((codec, scope, v))`: its writer's body (a procedure's too): the value `v` (the root lent: a
    borrow, the caller's value untouched) the root's binding, the scope written into its buffer, which is the result
    (a new owned byte vec); `gen_proc_read((codec,
    scope))` a procedure reader's body: the input its parameters `__data`, `__end` and `__pos0` (where it starts), its
    parameters bound by name (`root_name`)."""
    cf_impl(
        builder,
        top,
        "gen_proc_read",
        body(
            builder,
            *arguments(builder, "gen_proc_read", [("codec", codec_spec(builder)), ("scope", "scope")]),
            builder.let("res_t", builder.call_method(builder.use("codec"), "result", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            builder.let("__pos", builder.use("__pos0")),
                            builder.let(
                                "__x",
                                constant_call(
                                    builder,
                                    "gen_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(False),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("value", builder.use("__x")), entry("pos", builder.use("__pos"))
                                    ),
                                    lower_use(builder, "res_t"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_read_top",
        body(
            builder,
            *arguments(builder, "gen_read_top", [("codec", codec_spec(builder)), ("scope", "scope"), ("src", None)]),
            builder.let("res_t", builder.call_method(builder.use("codec"), "result", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            # the slice's parts: its data pointer and length (the slice is a view: nothing is
                            # copied, and the values read copy what they keep)
                            builder.let("__srcb", graft(builder, builder.use("src"))),
                            builder.let("__data", builder.field(builder.use("__srcb"), "data")),
                            builder.let("__end", usize(builder, builder.field(builder.use("__srcb"), "len"))),
                            builder.let("__pos", usize(builder, builder.number(0))),
                            builder.let("__rbase", builder.use("__pos")),
                            builder.let(
                                "__x",
                                constant_call(
                                    builder,
                                    "gen_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(False),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("value", builder.use("__x")), entry("pos", builder.use("__pos"))
                                    ),
                                    lower_use(builder, "res_t"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_write_top",
        body(
            builder,
            *arguments(builder, "gen_write_top", [("codec", codec_spec(builder)), ("scope", "scope"), ("v", None)]),
            builder.let(
                "rk",
                root_key(
                    builder,
                    builder.field(
                        inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", builder.use("scope"))),
                        "uid",
                    ),
                ),
            ),
            *bytes_lets(builder),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__wt",
                        builder.sequence(
                            builder.module_builder.bind_key(lower_use(builder, "rk"), graft(builder, builder.use("v"))),
                            builder.let(
                                "__buf",
                                constant_call(
                                    builder,
                                    "gen_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(True),
                                ),
                            ),
                            builder.module_builder.return_to("__wt", taken(builder, builder.use("__buf"), "btype")),
                        ),
                    ),
                ),
            ),
        ),
    )


def sugar(builder, top):
    """`read((codec, prefix, src))`: the top level scope `prefix` read from the byte slice `src` (slice-llvm.atz's
    slice of u8, a view: a byte vec's `slice()`, or `(ptr, len) as of` over any bytes) from its start: the result
    `{value, pos}` (it throws the codec's error); `write((codec, prefix, v))`: the value `v`
    (taken) written: a new owned byte vec."""
    cf_impl(
        builder,
        top,
        "read",
        body(
            builder,
            *arguments(
                builder, "inarybay_llvm.read", [("codec", codec_spec(builder)), ("prefix", "str"), ("src", None)]
            ),
            builder.let("fn", builder.call_method(builder.use("codec"), "reader", builder.use("prefix"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        lower_use(builder, "fn"),
                        builder.module_builder.as_(graft(builder, builder.use("src")), M(builder, "src_t")),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "write",
        body(
            builder,
            *arguments(
                builder, "inarybay_llvm.write", [("codec", codec_spec(builder)), ("prefix", "str"), ("v", None)]
            ),
            builder.let("fn", builder.call_method(builder.use("codec"), "writer", builder.use("prefix"))),
            builder.let("vt", builder.call_method(builder.use("codec"), "wval", builder.use("prefix"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        lower_use(builder, "fn"),
                        builder.module_builder.as_(graft(builder, builder.use("v")), lower_use(builder, "vt")),
                    ),
                ),
            ),
        ),
    )
