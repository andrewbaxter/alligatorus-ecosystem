"""inarybay-llvm.atz, part two: the codec, `build`, the scopes' states and the constant functions composing the code
of values (see inarybay_llvm.py for the module's description).

Generated code keeps one state per scope run, a local record binding named by the scope's key (`codec.state_key`):
an option per net the scope owns (the net's value; none until produced), an `i32` per fixed range (reading: where
its bytes start in the input) and an option of bytes per serial node (writing: its segment). A node's code reaches
the state of its own scope and of every scope around it by name, as the blocks nest. Reading, the input is the
byte pointer `__data` and the end `__end` of the current region (a sized region shadows it), the position `__pos`
and `__start` (the scope's start, for alignment); writing, the output is the byte vec `__out` of the current scope
(a nested scope's is a buffer of its own, its block's value), and a value whose net a structure yields (a scope's
root, an object's field) is not stored but read through what yields it.
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    body,
    cv_of,
    code_none,
    errs_t,
    fail_errs,
    fail_ret,
    graft,
    hf_rec,
    loc,
    must_ok,
    unwrap_cve_m,
    unwrap_m,
    xx,
)
from .gen import cf_impl, codec_lookup, gen_body, parts_object
from .iby_snip import G, S, args, ib, ib_call, key, lo, lo_key, push_code, ret_code, seq_codes, up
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


def M(e, name):
    """A module binding (a type, a dependency, a constructor) in a snippet."""
    return up(e, e.v(name))


def LIB(e, name):
    """An llvm-ir binding in a snippet."""
    return up(e, e.fld(e.v("lib"), name))


def i32(e, x):
    return e.mb.as_(x, M(e, "t_i32"))


def wrap(e, x, ty_expr):
    return e.call(e.fld(x, "wrap"), ty_expr)


def RT(e, name, *args):
    """In a snippet: a call of the runtime function `name`."""
    return e.call(M(e, name), args[0] if len(args) == 1 else e.tup(*args))


def trap(e):
    return e.call(LIB(e, "trap"), e.tup())


def state(e, var="stk"):
    """In a snippet: the state binding whose key is the host local `var`."""
    return e.mb.scope_use_key(lo(e, var))


def field(e, base, key_var):
    return e.mb.field(base, lo(e, key_var))


def throw(e, kind, fields=(), offset=None):
    """In a snippet: throws the codec's error of `kind` (its payload `fields`, (name, expression) pairs) at the node
    whose id the host local `nid` holds (a C string dependency), `offset` an i32 expression (none: a write error)."""
    payload = e.mb.as_(e.rec(*[p(n, x) for n, x in fields]), M(e, "ekp_" + kind)) if ERROR_KINDS[kind] else e.tup()
    err = e.mb.as_(
        e.rec(
            p("kind", e.call(M(e, "ek_" + kind), payload)),
            p("node", e.mb.field(e.call(lo(e, "nid"), e.tup()), e.n(0))),
            p("offset", i32(e, e.n(-1)) if offset is None else offset),
        ),
        M(e, "err_t"),
    )
    return e.call(LIB(e, "throw"), err)


def bytes_new(e):
    """In a snippet: an empty owned byte vec of the codec's graph (`bnew`, `bown` host locals)."""
    return e.mb.as_(e.call(lo(e, "bnew"), e.tup()), lo(e, "bown"))


def copy_bytes(e, bind, ptr_expr, n_expr):
    """Snippet statements binding `bind` to a new owned byte vec holding the `n_expr` bytes at `ptr_expr`."""
    return [
        e.let(bind + "_n", n_expr),
        e.let(bind, bytes_new(e)),
        e.call(e.fld(e.v(bind), "zeroed"), e.v(bind + "_n")),
        RT(e, "iby_copy", e.fld(e.v(bind), "data"), ptr_expr, e.v(bind + "_n")),
    ]


def codec_spec(e):
    return ("obj", e.lower(e.fld(e.v("codec"), "type")))


# --- the codec ---

NET_PARTS = [
    ("type", "eval_type"),
    ("opt", "eval_type"),
    ("ref", "eval_type"),
    ("some", "types_lower_empty"),
    ("none", "types_lower_empty"),
    ("lent", "eval_type"),
]


def codec_object(e, top):
    """The codec: the schema, the graph, the graph values by uid key, each net's types (`netinfo`), each scope's
    state type and key, each node's id (a C string dependency), each literal's data (a data dependency, by the
    literal's key: inarybay_llvm_nodes.lit_lets), the generated functions by prefix (readers, writers) and by
    procedure uid; the byte vec the graph's bytes are; `taken`, the nets whose value reading code has moved out of
    its slot so far (a later read of one is a generation error)."""
    parts_object(e, top, "netinfo", "inarybay-llvm net", NET_PARTS)
    ck = e.mb.types_constkey()
    T = lambda n: ib(e, "types", n)  # noqa: E731
    le = e.mb.eval_value()  # a dependency (a host value)
    fields = [
        ("schema", T("schema")),
        ("graph", e.fld(e.v("tml"), "graph", "type")),
        ("bytes", e.fld(e.v("tml"), "vecinfo", "type")),
        ("nets", e.map_type(ck, T("net"))),
        ("scopes", e.map_type(ck, T("scope"))),
        ("nodes", e.map_type(ck, T("node"))),
        ("ports", e.map_type(ck, T("port"))),
        ("netinfos", e.map_type(ck, e.fld(e.v("netinfo"), "type"))),
        ("states", e.map_type(ck, e.mb.eval_type())),
        ("wstates", e.map_type(ck, e.mb.eval_type())),
        ("results", e.map_type(ck, e.mb.eval_type())),
        ("ids", e.map_type(ck, le)),
        ("readers", e.map_type(e.mb.types_string(), le)),
        ("writers", e.map_type(e.mb.types_string(), le)),
        ("wvals", e.map_type(e.mb.types_string(), e.mb.eval_type())),
        ("rport", e.map_type(ck, e.list_type(ck))),
        ("relem", e.map_type(ck, e.list_type(ck))),
        ("preads", e.map_type(ck, le)),
        ("pwrites", e.map_type(ck, le)),
        ("lits", e.map_type(ck, le)),
        ("taken", e.map_type(ck, e.mb.types_int_box())),
        ("boxes", e.map_type(ck, e.fld(e.v("tm"), "handle", "type"))),
    ]
    top.append(e.let("codec", e.def_object(e.v("d"), "inarybay-llvm codec")))
    top.append(e.object_impl(e.v("codec"), e.rec(*[p(n, t_) for n, t_ in fields])))
    inner = lambda *xs: e.fld(e.v("inner"), *xs)  # noqa: E731

    def method(name, arg_t, ret, body_):
        top.append(e.method_impl(e.v("codec"), name, arg_t, e.option_type_some(ret), e.stage(body_)))

    for n, t_ in fields:
        method(n, e.tup(), t_, e.seq(e.ret(inner(n))))

    def lookup(map_name, k, what):
        """`what`: text, or an expression naming the missing thing."""
        what = e.s(what) if isinstance(what, str) else what
        return codec_lookup(
            e, inner(map_name), k, e.mb.panic(e.cat(e.s("inarybay-llvm: "), what, e.s(" is not of this codec")))
        )

    for name, map_name, t_ in [
        ("scope_by", "scopes", T("scope")),
        ("node_by", "nodes", T("node")),
        ("port_by", "ports", T("port")),
        ("net_by", "nets", T("net")),
        ("info_by", "netinfos", e.fld(e.v("netinfo"), "type")),
        ("id_by", "ids", le),
    ]:
        method(name, ck, t_, lookup(map_name, e.v("arg"), "the " + name[:-3]))
    method("state", T("scope"), e.mb.eval_type(), lookup("states", key(e, e.fld(e.v("arg"), "uid")), "the scope"))
    method("wstate", T("scope"), e.mb.eval_type(), lookup("wstates", key(e, e.fld(e.v("arg"), "uid")), "the scope"))
    method("result", T("scope"), e.mb.eval_type(), lookup("results", key(e, e.fld(e.v("arg"), "uid")), "the scope"))
    method(
        "info", T("net"), e.fld(e.v("netinfo"), "type"), lookup("netinfos", key(e, e.fld(e.v("arg"), "uid")), "the net")
    )
    method("reader", e.mb.types_string(), le, lookup("readers", e.v("arg"), "the prefix"))
    method("writer", e.mb.types_string(), le, lookup("writers", e.v("arg"), "the prefix"))
    method("wval", e.mb.types_string(), e.mb.eval_type(), lookup("wvals", e.v("arg"), "the prefix"))
    proc = e.cat(e.s("the procedure "), e.fld(e.v("arg"), "id"))
    method("pread", T("scope"), le, lookup("preads", key(e, e.fld(e.v("arg"), "uid")), proc))
    method("pwrite", T("scope"), le, lookup("pwrites", key(e, e.fld(e.v("arg"), "uid")), proc))


def slot_key(e, kind, uid):
    """A state field's key, in a host body: "n" a net's value, "p" a fixed range's position, "s" a segment, "r" a
    custom node's write result, then the uid's canonical text."""
    return key(e, e.cat(e.s(kind), e.call(e.eval_builtin("constkey_canonical"), key(e, uid))))


def state_key(e, uid):
    """The state binding's name for a scope (by its uid), in a host body."""
    return key(e, e.cat(e.s("__iby_st"), e.call(e.eval_builtin("constkey_canonical"), key(e, uid))))


def root_name(e, uid):
    """The name of the binding a structure yields a net's value through (writing: a scope's root; a procedure's
    parameter, also reading), by the net's uid, in a host body: a string (a function's parameter name)."""
    return e.cat(e.s("__iby_x"), e.call(e.eval_builtin("constkey_canonical"), key(e, uid)))


def root_key(e, uid):
    return key(e, root_name(e, uid))


def slots_object(e, top):
    """A scope's slots: the uids (keys) of the nets it owns (held in variables), of its fixed ranges and of its
    serial nodes."""
    ck = e.mb.types_constkey()
    parts = [("nets", e.list_type(ck)), ("ranges", e.list_type(ck)), ("segs", e.list_type(ck))]
    top.append(e.let("slots", e.def_object(e.v("d"), "inarybay-llvm slots")))
    top.append(e.object_impl(e.v("slots"), e.rec(*[p(n, t_) for n, t_ in parts])))
    for n, t_ in parts:
        top.append(
            e.method_impl(
                e.v("slots"), n, e.tup(), e.option_type_some(t_), e.stage(e.seq(e.ret(e.fld(e.v("inner"), n))))
            )
        )


def collect(e, top):
    """`collect((codec, scope))`: the scope and those nested in it (not entering procedures) registered: scopes,
    nodes, ports, nets by uid key; `slots_of((codec, scope))` the scope's slots."""
    T = lambda n: ib(e, "types", n)  # noqa: E731
    c = e.mb.field(e.v("arg"), e.n(0))
    sc = e.mb.field(e.v("arg"), e.n(1))
    put = lambda map_, k, v: e.call_m(map_, "put", e.tup(key(e, k), v))  # noqa: E731
    tm.set_func(
        e,
        top,
        "inarybay_llvm",
        "collect",
        e.tup(e.fld(e.v("codec"), "type"), T("scope")),
        None,
        e.seq(
            put(e.call_m0(c, "scopes"), e.fld(sc, "uid"), sc),
            e.foreach(
                e.fld(sc, "nodes"),
                "__n",
                e.seq(
                    put(e.call_m0(c, "nodes"), e.fld(e.v("__n"), "uid"), e.v("__n")),
                    e.foreach(
                        e.fld(e.v("__n"), "ports"),
                        "__p",
                        e.seq(
                            put(e.call_m0(c, "ports"), e.fld(e.v("__p"), "uid"), e.v("__p")),
                            e.let("__net", ib_call(e, "net_of", e.v("__p"))),
                            put(e.call_m0(c, "nets"), e.fld(e.v("__net"), "uid"), e.v("__net")),
                        ),
                    ),
                    e.foreach(
                        ib_call(e, "nested", e.v("__n")),
                        "__s",
                        e.call(e.lower(e.v("collect")), e.tup(c, e.v("__s"))),
                    ),
                ),
            ),
        ),
        declare=False,
    )
    ck = e.mb.types_constkey()
    tm.set_func(
        e,
        top,
        "inarybay_llvm",
        "slots_of",
        T("scope"),
        e.fld(e.v("slots"), "type"),
        e.seq(
            e.let("__nets", e.list_new(ck)),
            e.foreach(
                ib_call(e, "all_nets", e.v("arg")),
                "__net",
                e.if_only(
                    e.eq(e.fld(ib_call(e, "owner", e.v("__net")), "uid"), e.fld(e.v("arg"), "uid")),
                    e.match_of(
                        e.fld(e.v("__net"), "store"),
                        "__st",
                        e.seq(),
                        p(
                            "var",
                            e.if_only(
                                e.not_(e.eq(e.fld(e.fld(e.v("__net"), "type"), "len"), e.int_of(0))),
                                e.push(e.v("__nets"), key(e, e.fld(e.v("__net"), "uid"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("__ranges", e.list_new(ck)),
            e.let("__segs", e.list_new(ck)),
            e.foreach(
                e.fld(e.v("arg"), "serial_nodes"),
                "__n",
                e.seq(
                    e.push(e.v("__segs"), key(e, e.fld(e.v("__n"), "uid"))),
                    e.match_of(
                        e.fld(e.v("__n"), "kind"),
                        "__k",
                        e.seq(),
                        p("fixed_range", e.push(e.v("__ranges"), key(e, e.fld(e.v("__n"), "uid")))),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("slots"), "new")),
                    e.rec(p("nets", e.v("__nets")), p("ranges", e.v("__ranges")), p("segs", e.v("__segs"))),
                )
            ),
        ),
        declare=False,
    )


def tml(e, name, *fields):
    """A themodel-llvm failing host function's result in a constant function's body (its errors leave it)."""
    return unwrap_m(e, e.call(e.lower(e.fld(e.v("tml"), name)), e.rec(*fields)), e.mb.types_cve())


def _tml_ok(e, name, *fields):
    """A themodel-llvm failing host function's result in a failing host function's body (its errors leave it)."""
    return must_ok(e, e.call(e.lower(e.fld(e.v("tml"), name)), e.rec(*fields)))


def tm_ref(e, name, *args_):
    """themodel's `ref.<name>(args)` (a ref constructor) in a host body."""
    r = e.lower(e.fld(e.v("tm"), "ref"))
    return e.call(e.fld(r, name), e.tup() if not args_ else args_[0])


def _gen_body(e, name, *extra):
    """A generated function's body (gen.gen_body over the scope `s` by its key)."""
    return gen_body(e, name, lo_key(e, "s"), *extra)


def build(e, top):
    """`build_h({xx, loc, schema, graph})` (a failing host function): the codec (a host object: the constant
    functions of a caller lower it into the code they make), the schema validated, every type made in the context
    `xx`, the generated functions declared (dependencies: a module gets each when its code first uses it). A
    schema is a record (no constant), so a caller builds it where it calls this: in a constant function's body."""
    T = lambda n: ib(e, "types", n)  # noqa: E731
    ck = e.mb.types_constkey()
    le = e.mb.eval_value()
    g = a(e, "graph")
    c = e.v("c")
    xl = [p("xx", xx(e)), p("loc", loc(e))]
    lib = lambda n: e.lower(e.fld(e.v("lib"), n))  # noqa: E731

    def info_of(ref):
        """Host statements binding `__ni` to the netinfo of a value of the ref `ref`: its type, its option's types and
        constructors, and `lent`, the one type a value of the net is lent as (`lend_of`; a borrow type made once here:
        types compare by identity, so every lending site shares it)."""
        ht = e.lower(e.fld(e.v("tm"), "handle", "type"))
        return [
            e.let("__ty0", _tml_ok(e, "type_of", *xl, p("graph", g), p("ref", ref))),
            # a net of a named type the graph boxes (themodel-llvm: a type holding itself) carries the type itself:
            # `type_of` is the box, what a holder (a field, a payload, an element) stores; the holder boxes the value
            # it takes and reads its own through the box (inarybay_llvm_nodes `_box_*`, gen_val); its slot is an
            # option over the type itself (`option_of_type`)
            e.let(
                "__bh",
                e.match_of(
                    e.call_m0(ref, "view"),
                    "__rn",
                    e.opt_none(ht),
                    p(
                        "named",
                        e.if_else(
                            e.call_m(g, "boxed", e.fld(e.v("__rn"), "handle")),
                            e.opt_some(ht, e.fld(e.v("__rn"), "handle")),
                            e.opt_none(ht),
                        ),
                    ),
                ),
            ),
            e.let(
                "__ty",
                e.if_else(
                    e.fld(e.v("__bh"), "is_some"), e.call_m(g, "type", e.fld(e.v("__bh"), "value")), e.v("__ty0")
                ),
            ),
            e.let(
                "__oi",
                e.if_else(
                    e.fld(e.v("__bh"), "is_some"),
                    _tml_ok(e, "option_of_type", *xl, p("graph", g), p("type", e.v("__ty"))),
                    _tml_ok(e, "option_of", *xl, p("graph", g), p("ref", tm_ref(e, "option", ref))),
                ),
            ),
            e.let(
                "__lt",
                lend_of(
                    e,
                    ref,
                    e.v("__ty"),
                    e.call_m0(g, "bytes"),
                    lambda name, r: _tml_ok(e, name, *xl, p("graph", g), p("ref", r)),
                ),
            ),
            e.let(
                "__ni",
                e.call(
                    e.lower(e.fld(e.v("netinfo"), "new")),
                    e.rec(
                        p("type", e.v("__ty")),
                        p("opt", e.call_m0(e.v("__oi"), "type")),
                        p("ref", e.call_m0(e.v("__oi"), "ref")),
                        p("some", e.call_m0(e.v("__oi"), "some")),
                        p("none", e.call_m0(e.v("__oi"), "none")),
                        p("lent", e.v("__lt")),
                    ),
                ),
            ),
        ]

    def fn_throws_l(params, ret):
        return e.call(lib("h_fn_throws"), e.rec(p("params", params), p("ret", ret), p("throws", e.lower(e.v("err_t")))))

    def fn_throws(params, ret):
        return fn_throws_l(e.list_new(e.mb.eval_type(), *params), ret)

    def lend(net):
        """The type a value of the net is lent to a procedure as (the net's `lent`)."""
        return e.call_m0(e.call_m(c, "info", net), "lent")

    def root_type(scope):
        return e.call_m0(e.call_m(c, "info", ib_call(e, "net_of", ib_call(e, "root_port", scope))), "type")

    def res_type(rt):
        """Statements binding `__rm`, the result record's fields."""
        m = e.map_new(ck, e.mb.eval_type())
        return [
            e.let("__rm", m),
            e.call_m(e.v("__rm"), "put", e.tup(key(e, e.s("value")), rt)),
            e.call_m(e.v("__rm"), "put", e.tup(key(e, e.s("pos")), e.mb.as_(lib("i32"), e.mb.eval_type()))),
        ]

    body_ = e.seq(
        e.let("schema", a(e, "schema")),
        ib_call(e, "validate_schema", e.v("schema")),
        e.let(
            "c",
            e.call(
                e.lower(e.fld(e.v("codec"), "new")),
                e.rec(
                    p("schema", e.v("schema")),
                    p("graph", g),
                    p("bytes", e.call_m0(g, "bytes")),
                    *[
                        p(n, e.map_new(ck, t_))
                        for n, t_ in [
                            ("nets", e.lower(T("net"))),
                            ("scopes", e.lower(T("scope"))),
                            ("nodes", e.lower(T("node"))),
                            ("ports", e.lower(T("port"))),
                            ("netinfos", e.lower(e.fld(e.v("netinfo"), "type"))),
                            ("states", e.mb.eval_type()),
                            ("wstates", e.mb.eval_type()),
                            ("results", e.mb.eval_type()),
                            ("ids", le),
                            ("preads", le),
                            ("pwrites", le),
                            ("lits", le),
                        ]
                    ],
                    p("taken", e.map_new(ck, e.mb.types_int_box())),
                    p("boxes", e.map_new(ck, e.lower(e.fld(e.v("tm"), "handle", "type")))),
                    p("readers", e.map_new(e.mb.types_string(), le)),
                    p("writers", e.map_new(e.mb.types_string(), le)),
                    p("wvals", e.map_new(e.mb.types_string(), e.mb.eval_type())),
                    p("rport", e.map_new(ck, e.list_type(ck))),
                    p("relem", e.map_new(ck, e.list_type(ck))),
                ),
            ),
        ),
        e.foreach(e.fld(e.v("schema"), "tops"), "s", e.call(e.lower(e.v("collect")), e.tup(c, e.v("s")))),
        e.foreach(e.fld(e.v("schema"), "procs"), "s", e.call(e.lower(e.v("collect")), e.tup(c, e.v("s")))),
        # each net's types (a serial range's bytes or bits are its ref's type, as `ptype_ref` maps them)
        e.foreach(
            e.call_m0(c, "nets"),
            "__ne",
            e.seq(
                e.let("__net", e.fld(e.v("__ne"), "value")),
                e.if_only(
                    e.not_(e.eq(e.fld(e.fld(e.v("__net"), "type"), "len"), e.int_of(0))),
                    e.seq(
                        e.let(
                            "__r", ib_call(e, "ptype_ref", e.call_m(e.fld(e.v("__net"), "type"), "get", e.int_of(0)))
                        ),
                        *info_of(e.v("__r")),
                        e.call_m(e.call_m0(c, "netinfos"), "put", e.tup(e.fld(e.v("__ne"), "key"), e.v("__ni"))),
                        # a net of a named type the graph boxes (themodel-llvm: a type holding itself): its value is
                        # held as the box (`type_of` is the owned pointer); the handle, to box what the pass makes
                        e.match_of(
                            e.call_m0(e.v("__r"), "view"),
                            "__rn",
                            e.seq(),
                            p(
                                "named",
                                e.if_only(
                                    e.call_m(g, "boxed", e.fld(e.v("__rn"), "handle")),
                                    e.call_m(
                                        e.call_m0(c, "boxes"),
                                        "put",
                                        e.tup(e.fld(e.v("__ne"), "key"), e.fld(e.v("__rn"), "handle")),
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
        e.let("__bt", e.call_m0(e.call_m0(g, "bytes"), "type")),
        e.foreach(
            e.call_m0(c, "scopes"),
            "__se",
            e.seq(
                e.let("__sl", e.call(e.lower(e.v("slots_of")), e.fld(e.v("__se"), "value"))),
                e.let("__fm", e.map_new(ck, e.mb.eval_type())),
                e.let("__wm", e.map_new(ck, e.mb.eval_type())),
                e.foreach(
                    e.call_m0(e.v("__sl"), "nets"),
                    "__k",
                    e.call_m(
                        e.v("__fm"),
                        "put",
                        e.tup(
                            slot_key(e, "n", e.v("__k")),
                            e.call_m0(e.call_m(c, "info_by", e.v("__k")), "opt"),
                        ),
                    ),
                ),
                e.foreach(
                    e.call_m0(e.v("__sl"), "nets"),
                    "__k",
                    e.call_m(
                        e.v("__wm"),
                        "put",
                        e.tup(
                            slot_key(e, "n", e.v("__k")),
                            e.call_m0(e.call_m(c, "info_by", e.v("__k")), "opt"),
                        ),
                    ),
                ),
                e.foreach(
                    e.call_m0(e.v("__sl"), "ranges"),
                    "__k",
                    e.call_m(
                        e.v("__fm"), "put", e.tup(slot_key(e, "p", e.v("__k")), e.mb.as_(lib("i32"), e.mb.eval_type()))
                    ),
                ),
                e.foreach(
                    e.call_m0(e.v("__sl"), "segs"),
                    "__k",
                    e.call_m(e.v("__wm"), "put", e.tup(slot_key(e, "s", e.v("__k")), e.v("__bt"))),
                ),
                e.call_m(
                    e.call_m0(c, "states"),
                    "put",
                    e.tup(e.fld(e.v("__se"), "key"), e.call(lib("h_record"), e.v("__fm"))),
                ),
                e.call_m(
                    e.call_m0(c, "wstates"),
                    "put",
                    e.tup(e.fld(e.v("__se"), "key"), e.call(lib("h_record"), e.v("__wm"))),
                ),
            ),
        ),
        # each node's id, a C string (what an error names)
        e.foreach(
            e.call_m0(c, "nodes"),
            "__nn",
            e.call_m(
                e.call_m0(c, "ids"),
                "put",
                e.tup(
                    e.fld(e.v("__nn"), "key"),
                    e.call(
                        lib("cstr_dep"),
                        e.rec(
                            p("name", e.cat(e.s("iby_node_"), e.fld(e.fld(e.v("__nn"), "value"), "id"))),
                            p("text", e.fld(e.fld(e.v("__nn"), "value"), "id")),
                        ),
                    ),
                ),
            ),
        ),
        e.let("bref", e.call_m0(e.call_m0(c, "bytes"), "ref")),
        e.let("btype", e.call_m0(e.call_m0(c, "bytes"), "type")),
        # a procedure's reader `{value, pos}` from the input (`__data`, `__end`) at `__pos0` and writer appending its
        # value to `__out0`, each taking the parameters after those (by name, a borrow of each value). A dependency
        # with a body compiles it at once, and a procedure's body calls procedures (itself included), so every
        # procedure is declared first (`h_func_declare`, the codec holding the dependency) and given its body after
        # (`h_func_impl`).
        e.mb.try_catch_finally(
            e.seq(
                e.foreach(
                    e.fld(e.v("schema"), "procs"),
                    "s",
                    e.seq(
                        e.let("rt", root_type(e.v("s"))),
                        *res_type(e.v("rt")),
                        e.let("res_t", e.call(lib("h_record"), e.v("__rm"))),
                        e.call_m(e.call_m0(c, "results"), "put", e.tup(key(e, e.fld(e.v("s"), "uid")), e.v("res_t"))),
                        e.let("pnames", e.list_new(e.mb.types_string())),
                        e.let("ptypes", e.list_new(e.mb.eval_type())),
                        e.foreach(
                            e.fld(e.v("s"), "params"),
                            "pp",
                            e.seq(
                                e.let("pnet", ib_call(e, "net_of", e.fld(e.v("pp"), "port"))),
                                e.push(e.v("pnames"), root_name(e, e.fld(e.v("pnet"), "uid"))),
                                e.push(e.v("ptypes"), lend(e.v("pnet"))),
                            ),
                        ),
                        e.let("rnames", e.list_new(e.mb.types_string(), e.s("__data"), e.s("__end"), e.s("__pos0"))),
                        e.let(
                            "rtypes",
                            e.list_new(e.mb.eval_type(), e.call(lib("ptr"), lib("u8")), lib("i32"), lib("i32")),
                        ),
                        e.let("wnames", e.list_new(e.mb.types_string(), e.s("__iby_v"))),
                        e.let(
                            "wtypes",
                            e.list_new(e.mb.eval_type(), lend(ib_call(e, "net_of", ib_call(e, "root_port", e.v("s"))))),
                        ),
                        e.foreach(
                            e.v("pnames"),
                            "__pn",
                            e.seq(e.push(e.v("rnames"), e.v("__pn")), e.push(e.v("wnames"), e.v("__pn"))),
                        ),
                        e.foreach(
                            e.v("ptypes"),
                            "__pt",
                            e.seq(e.push(e.v("rtypes"), e.v("__pt")), e.push(e.v("wtypes"), e.v("__pt"))),
                        ),
                        e.call_m(
                            e.call_m0(c, "preads"),
                            "put",
                            e.tup(
                                key(e, e.fld(e.v("s"), "uid")),
                                e.call(
                                    lib("h_func_declare"),
                                    e.rec(
                                        p("name", e.cat(e.s("iby_pread_"), e.fld(e.v("s"), "id"))),
                                        p("params", e.v("rnames")),
                                        p("ty", fn_throws_l(e.v("rtypes"), e.v("res_t"))),
                                    ),
                                ),
                            ),
                        ),
                        e.call_m(
                            e.call_m0(c, "pwrites"),
                            "put",
                            e.tup(
                                key(e, e.fld(e.v("s"), "uid")),
                                e.call(
                                    lib("h_func_declare"),
                                    e.rec(
                                        p("name", e.cat(e.s("iby_pwrite_"), e.fld(e.v("s"), "id"))),
                                        p("params", e.v("wnames")),
                                        p("ty", fn_throws_l(e.v("wtypes"), e.v("btype"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
            ("__fe", errs_t(e), fail_errs(e, e.v("__fe"))),
            None,
        ),
        # the functions: a top level scope's reader `{value, pos}` from a byte vec borrowed from `at` and writer
        # appending the value to a byte vec; a procedure's reader and writer (parameters after those)
        e.foreach(
            e.fld(e.v("schema"), "tops"),
            "s",
            e.seq(
                e.let("rt", root_type(e.v("s"))),
                *res_type(e.v("rt")),
                e.let("res_t", e.call(lib("h_record"), e.v("__rm"))),
                e.call_m(e.call_m0(c, "results"), "put", e.tup(key(e, e.fld(e.v("s"), "uid")), e.v("res_t"))),
                e.match_of(
                    e.fld(e.v("s"), "config"),
                    "cfg",
                    e.mb.panic(e.s("inarybay-llvm: a top level scope without a config")),
                    p(
                        "some",
                        e.seq(
                            e.if_only(
                                e.fld(e.v("cfg"), "read"),
                                e.call_m(
                                    e.call_m0(c, "readers"),
                                    "put",
                                    e.tup(
                                        e.fld(e.v("cfg"), "prefix"),
                                        tm.func_dep(
                                            e,
                                            lib("h_func_dep"),
                                            e.cat(e.s("iby_read_"), e.fld(e.v("cfg"), "prefix")),
                                            ["__iby_src", "__iby_at"],
                                            fn_throws([e.v("bref"), lib("i32")], e.v("res_t")),
                                            _gen_body(e, "gen_read_top", e.v("__iby_src"), e.v("__iby_at")),
                                        ),
                                    ),
                                ),
                            ),
                            e.if_only(
                                e.fld(e.v("cfg"), "write"),
                                e.call_m(
                                    e.call_m0(c, "wvals"),
                                    "put",
                                    e.tup(e.fld(e.v("cfg"), "prefix"), e.v("rt")),
                                ),
                            ),
                            e.if_only(
                                e.fld(e.v("cfg"), "write"),
                                e.call_m(
                                    e.call_m0(c, "writers"),
                                    "put",
                                    e.tup(
                                        e.fld(e.v("cfg"), "prefix"),
                                        tm.func_dep(
                                            e,
                                            lib("h_func_dep"),
                                            e.cat(e.s("iby_write_"), e.fld(e.v("cfg"), "prefix")),
                                            ["__iby_v"],
                                            fn_throws([e.v("rt")], e.v("btype")),
                                            _gen_body(e, "gen_write_top", e.v("__iby_v")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        e.mb.try_catch_finally(
            e.seq(
                e.foreach(
                    e.fld(e.v("schema"), "procs"),
                    "s",
                    e.seq(
                        e.call(
                            lib("h_func_impl"),
                            e.rec(
                                p("dep", e.call_m(c, "pread", e.v("s"))),
                                p("body", _gen_body(e, "gen_proc_read")),
                            ),
                        ),
                        e.call(
                            lib("h_func_impl"),
                            e.rec(
                                p("dep", e.call_m(c, "pwrite", e.v("s"))),
                                p("body", _gen_body(e, "gen_write_top", e.v("__iby_v"))),
                            ),
                        ),
                    ),
                )
            ),
            ("__fe", errs_t(e), fail_errs(e, e.v("__fe"))),
            None,
        ),
        e.ret(c),
    )
    tm.set_func(
        e,
        top,
        "inarybay_llvm",
        "build_h",
        e.rec(
            p("xx", tm.xx_t(e)),
            p("loc", tm.loc_t(e)),
            p("schema", T("schema")),
            p("graph", e.fld(e.v("tml"), "graph", "type")),
        ),
        e.fld(e.v("codec"), "type"),
        body_,
        declare=False,
        fails=True,
    )


def scopes(e, top):
    """`gen_init((codec, scope, write))`: the scope's fresh state (every option none, positions 0; writing, a fixed
    range's segment its zeroed buffer, there from the start: a nested scope's node may write into it first);
    `gen_scope((codec, scope, pass))`: the scope's block: its state bound, its nodes' code, and its value (reading:
    the root, taken out of its slot; writing: the scope's output buffer, both phases run into it)."""
    ck = e.mb.types_constkey()
    er = lambda cv: e.eresult_ok(e.mb.types_cve(), cv)  # noqa: E731
    put = lambda k, cv: e.call_m(e.v("fields"), "put", e.tup(k, er(cv)))  # noqa: E731
    cf_impl(
        e,
        top,
        "gen_init",
        body(
            e,
            *args(e, "gen_init", [("codec", codec_spec(e)), ("scope", "scope"), ("write", "bool")]),
            e.let("fields", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            e.let("sl", e.call(e.lower(e.v("slots_of")), e.v("scope"))),
            e.foreach(
                e.call_m0(e.v("sl"), "nets"),
                "__k",
                e.seq(
                    e.let("none", e.call_m0(e.call_m(e.v("codec"), "info_by", e.v("__k")), "none")),
                    put(slot_key(e, "n", e.v("__k")), S(e, e.call(lo(e, "none"), e.tup()))),
                ),
            ),
            *bytes_lets(e),
            e.if_else(
                e.v("write"),
                e.foreach(
                    e.call_m0(e.v("sl"), "segs"),
                    "__k",
                    e.seq(
                        e.let("__n", e.call_m(e.v("codec"), "node_by", e.v("__k"))),
                        e.let("__len", e.rec(p("v", e.int_of(0)))),
                        e.match_of(
                            e.fld(e.v("__n"), "kind"),
                            "__nk",
                            e.seq(),
                            p("fixed_range", e.mb.set(e.fld(e.v("__len"), "v"), e.fld(e.v("__nk"), "len"))),
                        ),
                        e.let("len", e.fld(e.v("__len"), "v")),
                        put(
                            slot_key(e, "s", e.v("__k")),
                            S(
                                e,
                                _zeroed_bytes(e, i32(e, lo(e, "len"))),
                            ),
                        ),
                    ),
                ),
                e.foreach(
                    e.call_m0(e.v("sl"), "ranges"),
                    "__k",
                    put(slot_key(e, "p", e.v("__k")), S(e, i32(e, e.n(0)))),
                ),
            ),
            ret_code(
                e,
                unwrap_cve_m(
                    e,
                    tm.cast_value(
                        e,
                        xx(e),
                        loc(e),
                        e.if_else(
                            e.v("write"),
                            e.call_m(e.v("codec"), "wstate", e.v("scope")),
                            e.call_m(e.v("codec"), "state", e.v("scope")),
                        ),
                        cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
                    ),
                ),
            ),
        ),
    )
    _scope_fns(e, top)
    # gen_nodes((codec, scope, pass)): the scope's nodes' code in the pass's order (the stream phase: the serial
    # nodes in stream order)
    cf_impl(
        e,
        top,
        "gen_nodes",
        body(
            e,
            *args(e, "gen_nodes", [("codec", codec_spec(e)), ("scope", "scope"), ("pass", "int")]),
            e.let("codes", e.list_new(tm.code_t(e))),
            e.let(
                "ns",
                e.if_else(
                    e.eq(e.v("pass"), e.int_of(STREAM)),
                    e.fld(e.v("scope"), "serial_nodes"),
                    ib_call(e, "order", e.v("scope"), e.eq(e.v("pass"), e.int_of(WRITE))),
                ),
            ),
            e.foreach(
                e.v("ns"),
                "n",
                push_code(
                    e,
                    "codes",
                    S(e, G(e, "gen_node", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "n"), lo(e, "pass"))),
                ),
            ),
            ret_code(e, seq_codes(e, e.v("codes"))),
        ),
    )


def _scope_fns(e, top):
    """`gen_scope((codec, scope, write))`; `gen_scope_stop((codec, scope, port))`, reading: after the nodes, the
    value of `port` (an array element's `stop`) set to the binding the caller made (`stop_key`);
    `gen_scope_tag((codec, scope, port, outer, tag))`, writing: after the value phase, the value of `port` (a default
    variant's tag) assigned to the enum's `tag` port of the scope `outer` (an owned copy of bytes or text)."""
    seeks = ib_call(e, "needs_seek", e.v("scope"))
    lets = [
        e.let("stk", state_key(e, e.fld(e.v("scope"), "uid"))),
        *bytes_lets(e),
        e.let("fixups", and_(e, ib_call(e, "is_stream_root", e.v("scope")), seeks)),
    ]

    def init(write):
        return e.let("init", S(e, G(e, "gen_init", lo(e, "codec"), lo_key(e, "scope"), e.b(write))))

    def read_code(tail):
        return [
            init(False),
            e.let("rp", ib_call(e, "root_port", e.v("scope"))),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__sc",
                        e.seq(
                            e.let("__start", e.v("__pos")),
                            e.mb.bind_key(lo(e, "stk"), graft(e, e.v("init"))),
                            G(e, "gen_nodes", lo(e, "codec"), lo_key(e, "scope"), e.n(READ)),
                            *tail,
                            e.mb.return_to(
                                "__sc", G(e, "gen_take", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "rp"))
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def write_code(tail, fixups, root_assign):
        fx = [e.let("__fx", bytes_new(e))] if fixups else []
        apply = []
        if fixups:
            apply = [
                e.let(
                    "__fl",
                    RT(
                        e,
                        "iby_fixups_len",
                        e.fld(e.v("__fx"), "data"),
                        e.fld(e.v("__fx"), "len"),
                        e.fld(e.v("__out"), "len"),
                    ),
                ),
                e.call(e.fld(e.v("__out"), "zeroed"), e.v("__fl")),
                RT(
                    e,
                    "iby_fixups_apply",
                    e.fld(e.v("__out"), "data"),
                    e.v("__fl"),
                    e.fld(e.v("__fx"), "data"),
                    e.fld(e.v("__fx"), "len"),
                ),
            ]
        return ret_code(
            e,
            S(
                e,
                e.mb.labeled(
                    "__sc",
                    e.seq(
                        e.let("__out", bytes_new(e)),
                        *fx,
                        e.mb.bind_key(lo(e, "stk"), graft(e, e.v("init"))),
                        *root_assign,
                        G(e, "gen_nodes", lo(e, "codec"), lo_key(e, "scope"), e.n(WRITE)),
                        *tail,
                        G(e, "gen_nodes", lo(e, "codec"), lo_key(e, "scope"), e.n(STREAM)),
                        *apply,
                        e.mb.return_to("__sc", taken(e, e.v("__out"), "btype")),
                    ),
                ),
            ),
        )

    def writing(tail):
        # A root held in a range (a fixed range's bytes or bits as the scope's root) is not a binding the nodes
        # read: its value (`gen_named`) is assigned into the range before the nodes write.
        root_assign = [
            G(
                e,
                "gen_assign",
                lo(e, "codec"),
                lo_key(e, "scope"),
                lo_key(e, "rp"),
                G(e, "gen_named", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "rp")),
                e.b(True),
            )
        ]

        def code(ra):
            return e.if_else(e.v("fixups"), write_code(tail, True, ra), write_code(tail, False, ra))

        return e.seq(
            init(True),
            e.let("rp", ib_call(e, "root_port", e.v("scope"))),
            e.match_of(
                e.fld(ib_call(e, "net_of", e.v("rp")), "store"),
                "__rs",
                None,
                p("var", code([])),
                p("slice", code(root_assign)),
                p("bits", code(root_assign)),
            ),
        )

    cf_impl(
        e,
        top,
        "gen_scope",
        body(
            e,
            *args(e, "gen_scope", [("codec", codec_spec(e)), ("scope", "scope"), ("write", "bool")]),
            *lets,
            e.if_else(e.v("write"), writing([]), e.seq(*read_code([]))),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_scope_stop",
        body(
            e,
            *args(e, "gen_scope_stop", [("codec", codec_spec(e)), ("scope", "scope"), ("port", "port")]),
            *lets,
            e.let("sk", stop_key(e, e.fld(e.v("port"), "uid"))),
            *read_code(
                [
                    e.mb.set(
                        e.mb.scope_use_key(lo(e, "sk")),
                        G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "port"), e.b(False)),
                    )
                ]
            ),
        ),
    )
    tag_val = G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "port"), e.b(True))
    assign = lambda v: G(  # noqa: E731
        e, "gen_assign", lo(e, "codec"), lo_key(e, "outer"), lo_key(e, "tag"), v, e.b(True)
    )
    cf_impl(
        e,
        top,
        "gen_scope_tag",
        body(
            e,
            *args(
                e,
                "gen_scope_tag",
                [
                    ("codec", codec_spec(e)),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("outer", "scope"),
                    ("tag", "port"),
                ],
            ),
            *lets,
            e.let("net", ib_call(e, "net_of", e.v("port"))),
            e.if_else(
                is_byte_vec(e, e.v("net")),
                writing(
                    [
                        *copy_bytes(e, "__tv", e.fld(tag_val, "data"), e.fld(tag_val, "len")),
                        assign(e.v("__tv")),
                    ]
                ),
                writing([e.let("__tv", tag_val), assign(e.v("__tv"))]),
            ),
        ),
    )


def stop_key(e, uid):
    """The name of the binding an array's loop reads an element's `stop` from, by the port's uid, in a host body."""
    return key(e, e.cat(e.s("__iby_stop"), e.call(e.eval_builtin("constkey_canonical"), key(e, uid))))


def is_byte_vec(e, net):
    """Host: whether the net's values are bytes or text (byte vecs: an owned copy is made where one is stored)."""
    return e.match_of(
        e.call_m0(ib_call(e, "ptype_ref", e.call_m(e.fld(net, "type"), "get", e.int_of(0))), "view"),
        "__bv",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        p("bytes", e.mb.as_(e.b(True), e.mb.types_bool())),
        p("string", e.mb.as_(e.b(True), e.mb.types_bool())),
    )


def lend_of(e, ref_expr, type_expr, bytes_info, info_call):
    """Host: the type a value of the ref `ref_expr` (its type `type_expr`) is lent as, where code binds or passes it
    without taking it: bytes and text, lists, options and maps as their borrow types (`bytes_info` the graph's byte
    vec info, `info_call(name, ref)` themodel-llvm's `list_of`/`option_of`/`map_of` info); a struct or union holding
    owned values (it drops) as lifetimes.atz's shared borrow of it (`lifetimes.ref`: fields and payloads read through
    it); any other value as itself (a copy)."""
    lent = lambda x: e.mb.return_to("__ld", x)  # noqa: E731
    return e.mb.labeled(
        "__ld",
        e.seq(
            e.match_of(
                e.call_m0(ref_expr, "view"),
                "__lv",
                e.seq(),
                p("bytes", lent(e.call_m0(bytes_info, "ref"))),
                p("string", lent(e.call_m0(bytes_info, "ref"))),
                *[
                    p(kind, lent(e.call_m0(info_call(kind + "_of", ref_expr), "ref")))
                    for kind in ["list", "option", "map"]
                ],
            ),
            e.if_only(
                e.fld(e.call(e.mb.eval_aspect_lookup(), e.tup(type_expr, e.lower(e.v("drop_i")), xx(e))), "is_some"),
                lent(hf_rec(e, "c_ref", p("xx", xx(e)), p("loc", loc(e)), p("type", type_expr))),
            ),
            lent(type_expr),
        ),
    )


def assign_does(e, port_var, write):
    """Host lets binding `adoes`: whether `gen_assign` of the port in the pass makes any code (a store, or a check of
    the stored value), so a caller evaluates the value only then: a reference evaluated and never consumed keeps a
    reservation on its root."""
    return [
        e.let("net", ib_call(e, "net_of", e.v(port_var))),
        e.let("amode", ib_call(e, "assign_mode", e.v(port_var), e.mb.as_(e.b(write), e.mb.types_bool()))),
        *_structural(e, write),
        e.let(
            "avar",
            e.match_of(
                e.fld(e.v("net"), "store"),
                "__as",
                e.mb.as_(e.b(False), e.mb.types_bool()),
                p("var", e.mb.as_(e.b(True), e.mb.types_bool())),
            ),
        ),
        e.let(
            "adoes",
            e.if_else(
                e.eq(e.v("amode"), e.int_of(2)),
                e.mb.as_(e.b(True), e.mb.types_bool()),
                and_(
                    e,
                    e.eq(e.v("amode"), e.int_of(1)),
                    e.if_else(e.v("avar"), e.eq(e.v("wkind"), e.int_of(0)), e.mb.as_(e.b(True), e.mb.types_bool())),
                ),
            ),
        ),
    ]


def and_(e, x, y):
    return e.if_else(x, y, e.mb.as_(e.b(False), e.mb.types_bool()))


def bytes_lets(e):
    """Host lets in a constant function (`codec` bound): the byte vec's constructor `bnew` and adopting type `bown`
    (`bytes_new`)."""
    return [
        e.let("bnew", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "new")),
        e.let("bown", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "own")),
        e.let("btype", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "type")),
    ]


def taken(e, value, type_var):
    """In a snippet: `value` (a binding) taken as the type bound as `type_var`: an owned binding moves out (a labeled
    block's or match arm's value is not taken by itself: the binding would drop as the block or arm ends); a plain
    value is itself."""
    return e.mb.as_(value, lo(e, type_var))


def _zeroed_bytes(e, n_expr):
    """In a snippet: a new owned byte vec of `n_expr` zero bytes (none: empty)."""
    return e.mb.labeled(
        "__zb",
        e.seq(
            e.let("__b", bytes_new(e)),
            e.call(e.fld(e.v("__b"), "zeroed"), n_expr),
            e.mb.return_to("__zb", e.call(e.fld(e.v("__b"), "move"), e.tup())),
        ),
    )


def _structural(e, write):
    """Host: whether the pass yields the value of `net` through a structure rather than storing it (`wkind`: 0 no,
    1 a binding named by the net, `root_key`, 2 an object's field): writing, its winning producer is a scope's root
    or a procedure's parameter (1) or an object's field (2, the field of the object's value); reading, a procedure's
    parameter (1). Binds `wsrc` to that producer."""
    arms = [p("param", e.mb.set(e.fld(e.v("wk"), "v"), e.int_of(1)))]
    if write:
        arms += [
            p("root", e.mb.set(e.fld(e.v("wk"), "v"), e.int_of(1))),
            p("object", e.mb.set(e.fld(e.v("wk"), "v"), e.int_of(2))),
        ]
    return [
        e.let("ws", ib_call(e, "writers", e.v("net"), e.mb.as_(e.b(write), e.mb.types_bool()))),
        e.let("wk", e.rec(p("v", e.int_of(0)))),
        e.if_only(
            e.not_(e.eq(e.fld(e.v("ws"), "len"), e.int_of(0))),
            e.seq(
                e.let("wsrc", e.call_m(e.v("ws"), "get", e.int_of(0))),
                e.match_of(e.fld(e.fld(e.v("wsrc"), "node"), "kind"), "__wk", e.seq(), *arms),
            ),
        ),
        e.let("wkind", e.fld(e.v("wk"), "v")),
    ]


def values(e, top):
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
        e.let("net", ib_call(e, "net_of", e.v("port"))),
        e.let("nid", e.call_m(e.v("codec"), "id_by", key(e, e.fld(e.fld(e.v("port"), "node"), "uid")))),
        e.let("owner", ib_call(e, "owner", e.v("net"))),
        e.let("stk", state_key(e, e.fld(e.v("owner"), "uid"))),
        e.let("slk", slot_key(e, "n", e.fld(e.v("net"), "uid"))),
        # whether a holder of the net's value stores it as a box (the graph boxes its named type): writing, the value
        # read out of its holder (a field of the parent's value, an element of the array's) is read through the box
        e.let("bxd", e.call_m(e.call_m0(e.v("codec"), "boxes"), "has", key(e, e.fld(e.v("net"), "uid")))),
    ]

    def seg_lets(sv):
        """Host lets for a range-held net (`sv` its store's payload): the segment's state key `sgk`, its position key
        `spk` and segment key `ssk`."""
        return [
            e.let("seg", e.fld(sv, "seg")),
            e.let("sgk", state_key(e, e.fld(e.fld(e.v("seg"), "scope"), "uid"))),
            e.let("spk", slot_key(e, "p", e.fld(e.v("seg"), "uid"))),
            e.let("ssk", slot_key(e, "s", e.fld(e.v("seg"), "uid"))),
        ]

    def at_seg(write, use):
        """In a snippet: `use(ptr)` (a snippet expression over the pointer to the segment's first byte: reading, in
        the input; writing, its buffer, a field of the writing state)."""
        if write:
            return use(e.fld(field(e, state(e, "sgk"), "ssk"), "data"))
        return use(e.mb.operator_add(e.v("__data"), field(e, state(e, "sgk"), "spk")))

    def held(place, raw):
        """In a snippet: the payload of the option at `place` (a state's slot) left in it: a plain value copied; a
        value that drops (`raw`) matched through the option's borrow (`ref`, a borrow of the slot): the payload comes
        out as a reference derived from the borrow, in place (its leaves the slot's places, collections/tagged.py's
        `payload_of` through the borrow's union aspect), so a union payload is matched and a struct's fields are read
        through it, nothing moving. Each slot is assigned once, before every read of it, the state outliving the
        reads: a net read after a structure took its value is the schema's error (`var_val`)."""
        if not raw:
            return e.match_of(place, "__bw", None, p("some", e.v("__bw")), p("none", trap(e)))
        return e.match_of(e.mb.as_(place, lo(e, "ref")), "__hx", None, p("some", e.v("__hx")), p("none", trap(e)))

    info = [
        e.let("ni", e.call_m(e.v("codec"), "info", e.v("net"))),
        e.let("ref", e.call_m0(e.v("ni"), "ref")),
        e.let("vty", e.call_m0(e.v("ni"), "type")),
        e.let("some", e.call_m0(e.v("ni"), "some")),
        e.let("lent", e.call_m0(e.v("ni"), "lent")),
        *bytes_lets(e),
    ]

    def slice_val(write):
        return [
            e.let("start", e.fld(e.v("__s"), "start")),
            e.let("len", e.fld(e.v("__s"), "len")),
            ret_code(
                e,
                S(
                    e,
                    at_seg(
                        write,
                        lambda ptr: e.mb.labeled(
                            "__sv",
                            e.seq(
                                *copy_bytes(e, "__cb", e.mb.operator_add(ptr, lo(e, "start")), i32(e, lo(e, "len"))),
                                e.mb.return_to("__sv", taken(e, e.v("__cb"), "btype")),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def bits_val(write):
        return [
            e.let("sb", e.fld(e.v("__s"), "start_bit")),
            e.let("nb", e.fld(e.v("__s"), "bits")),
            e.let("msb", e.fld(e.v("__s"), "msb")),
            ret_code(
                e,
                S(
                    e,
                    at_seg(
                        write,
                        lambda ptr: wrap(
                            e,
                            RT(
                                e,
                                "iby_bits_get",
                                ptr,
                                i32(e, lo(e, "sb")),
                                i32(e, lo(e, "nb")),
                                e.mb.as_(lo(e, "msb"), M(e, "t_i1")),
                            ),
                            lo(e, "vty"),
                        ),
                    ),
                ),
            ),
        ]

    def rc(mk):
        """The value `mk()` (a snippet, made once per use), read out of its holder, as the result: a boxed net's
        through its box (the box's one element, in place: a borrow of the box reads as a borrow of the value)."""
        return e.seq(
            e.if_only(e.v("bxd"), ret_code(e, S(e, e.call(e.fld(mk(), "at"), i32(e, e.n(0)))))),
            ret_code(e, S(e, mk())),
        )

    def named_val():
        """Host statements, writing: the value of `net` where a binding yields it: a nested scope's root is its
        parent's port value (a sized, captured, positioned or scanned region's) or an element of an array's value
        (`relem`: its scope, port and the index's binding name); else a binding by name (`rk`: the writer's value, a
        match's payload, a procedure's parameter)."""
        rget = lambda m: e.call_m(e.call_m0(e.v("codec"), m), "get", e.v("nk"))  # noqa: E731
        return [
            e.let("nk", key(e, e.fld(e.v("net"), "uid"))),
            e.let("rk", root_key(e, e.fld(e.v("net"), "uid"))),
            e.if_only(
                e.call_m(e.call_m0(e.v("codec"), "rport"), "has", e.v("nk")),
                e.seq(
                    e.let("rsrc", rget("rport")),
                    e.let("rsc", e.call_m(e.v("rsrc"), "get", e.int_of(0))),
                    e.let("rpt", e.call_m(e.v("rsrc"), "get", e.int_of(1))),
                    ret_code(e, S(e, G(e, "gen_val", lo(e, "codec"), lo(e, "rsc"), lo(e, "rpt"), e.b(True)))),
                ),
            ),
            e.if_only(
                e.call_m(e.call_m0(e.v("codec"), "relem"), "has", e.v("nk")),
                e.seq(
                    e.let("rsrc", rget("relem")),
                    e.let("rsc", e.call_m(e.v("rsrc"), "get", e.int_of(0))),
                    e.let("rpt", e.call_m(e.v("rsrc"), "get", e.int_of(1))),
                    e.let("rai", e.call_m(e.v("rsrc"), "get", e.int_of(2))),
                    rc(
                        lambda: e.call(
                            e.fld(G(e, "gen_val", lo(e, "codec"), lo(e, "rsc"), lo(e, "rpt"), e.b(True)), "at"),
                            e.mb.scope_use_key(lo(e, "rai")),
                        )
                    ),
                ),
            ),
            ret_code(e, S(e, e.mb.scope_use_key(lo(e, "rk")))),
        ]

    def var_val(write):
        stored = e.if_else(
            e.fld(e.call(e.mb.eval_aspect_lookup(), e.tup(e.v("vty"), e.lower(e.v("drop_i")), xx(e))), "is_some"),
            ret_code(e, S(e, held(field(e, state(e), "slk"), True))),
            ret_code(e, S(e, held(field(e, state(e), "slk"), False))),
        )
        if not write:
            return e.seq(
                e.if_only(
                    e.call_m(e.call_m0(e.v("codec"), "taken"), "has", key(e, e.fld(e.v("net"), "uid"))),
                    fail_ret(e)(
                        e.cat(
                            e.s("inarybay-llvm: the value of net "),
                            ib_call(e, "net_describe", e.v("net")),
                            e.s(" is read after a structure took it"),
                        )
                    ),
                ),
                *_structural(e, False),
                e.if_only(e.eq(e.v("wkind"), e.int_of(1)), ret_code(e, S(e, e.mb.scope_use_key(lo(e, "rk"))))),
                stored,
            )
        return e.seq(
            *_structural(e, True),
            # a binding yields the value (`gen_named`)
            e.if_only(
                e.eq(e.v("wkind"), e.int_of(1)),
                ret_code(e, S(e, G(e, "gen_named", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "port")))),
            ),
            e.if_only(
                e.eq(e.v("wkind"), e.int_of(2)),
                e.seq(
                    # the object's field: its value is the object's value's field
                    e.let("wsrc", e.call_m(e.v("ws"), "get", e.int_of(0))),
                    e.let("ofp", ib_call(e, "port_named", e.fld(e.v("wsrc"), "node"), e.s("output"))),
                    e.let("fname", e.rec(p("v", e.mb.as_(e.s(""), e.mb.types_string())))),
                    e.foreach(
                        e.fld(e.fld(e.v("wsrc"), "node"), "fields"),
                        "__of",
                        e.if_only(
                            e.eq(e.fld(e.fld(e.v("__of"), "port"), "uid"), e.fld(e.v("wsrc"), "uid")),
                            e.mb.set(e.fld(e.v("fname"), "v"), e.call_m0(e.fld(e.v("__of"), "field"), "name")),
                        ),
                    ),
                    e.let("fk", key(e, e.fld(e.v("fname"), "v"))),
                    rc(
                        lambda: e.mb.field(
                            G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "ofp"), e.b(True)),
                            lo(e, "fk"),
                        )
                    ),
                ),
            ),
            stored,
        )

    def val_body(write):
        return e.match_of(
            e.fld(e.v("net"), "store"),
            "__s",
            None,
            p("var", e.seq(e.let("rk", root_key(e, e.fld(e.v("net"), "uid"))), var_val(write))),
            p("slice", e.seq(*seg_lets(e.v("__s")), *slice_val(write))),
            p("bits", e.seq(*seg_lets(e.v("__s")), *bits_val(write))),
        )

    cf_impl(
        e,
        top,
        "gen_val",
        body(
            e,
            *args(e, "gen_val", [("codec", codec_spec(e)), ("scope", "scope"), ("port", "port"), ("write", "bool")]),
            *prelude,
            *info,
            e.if_else(e.v("write"), val_body(True), val_body(False)),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_named",
        body(
            e,
            *args(e, "gen_named", [("codec", codec_spec(e)), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *named_val(),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_take",
        body(
            e,
            *args(e, "gen_take", [("codec", codec_spec(e)), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *info,
            e.match_of(
                e.fld(e.v("net"), "store"),
                "__s",
                None,
                p(
                    "var",
                    e.seq(
                        *_structural(e, False),
                        e.if_only(
                            e.eq(e.v("wkind"), e.int_of(1)),
                            fail_ret(e)(
                                e.cat(
                                    e.s("inarybay-llvm: a procedure's parameter can't be taken into a structure (net "),
                                    ib_call(e, "net_describe", e.v("net")),
                                    e.s(")"),
                                ),
                            ),
                        ),
                        e.call_m(
                            e.call_m0(e.v("codec"), "taken"),
                            "put",
                            e.tup(key(e, e.fld(e.v("net"), "uid")), e.mb.as_(e.int_of(1), e.mb.types_int_box())),
                        ),
                        # a value that drops moves out of its slot (the slot's `move()`: the field moves out of
                        # the state, the match then moves the payload out); a plain one is copied
                        e.if_else(
                            e.fld(
                                e.call(e.mb.eval_aspect_lookup(), e.tup(e.v("vty"), e.lower(e.v("drop_i")), xx(e))),
                                "is_some",
                            ),
                            ret_code(
                                e,
                                S(
                                    e,
                                    e.match_of(
                                        e.call(e.fld(field(e, state(e), "slk"), "move"), e.tup()),
                                        "__tk",
                                        None,
                                        p("some", taken(e, e.v("__tk"), "vty")),
                                        p("none", trap(e)),
                                    ),
                                ),
                            ),
                            ret_code(
                                e,
                                S(
                                    e,
                                    e.match_of(
                                        field(e, state(e), "slk"),
                                        "__tk",
                                        None,
                                        p("some", taken(e, e.v("__tk"), "vty")),
                                        p("none", trap(e)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                p("slice", e.seq(*seg_lets(e.v("__s")), *slice_val(False))),
                p("bits", e.seq(*seg_lets(e.v("__s")), *bits_val(False))),
            ),
        ),
    )
    value = graft(e, e.v("value"))

    def store_var(write):
        stored = ret_code(e, S(e, e.mb.set(field(e, state(e), "slk"), e.call(lo(e, "some"), value))))
        return e.seq(
            *_structural(e, write),
            e.if_only(e.not_(e.eq(e.v("wkind"), e.int_of(0))), ret_code(e, S(e, e.seq()))),
            stored,
        )

    assign = lambda write: e.match_of(  # noqa: E731
        e.fld(e.v("net"), "store"),
        "__s",
        None,
        p("var", store_var(write)),
        p(
            "slice",
            e.seq(
                *seg_lets(e.v("__s")),
                e.let("start", e.fld(e.v("__s"), "start")),
                e.let("len", e.fld(e.v("__s"), "len")),
                # writing into the segment's buffer; reading, the range's bytes are where they are
                (
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                # the value's code runs once: lent (bound as the net's borrow type, held where it
                                # is: an owned field stays in place), then read through the binding
                                e.let("__sv", e.mb.as_(value, lo(e, "lent"))),
                                e.if_only(
                                    e.not_(e.eq(e.fld(e.v("__sv"), "len"), lo(e, "len"))),
                                    throw(
                                        e,
                                        "length",
                                        [("len", e.fld(e.v("__sv"), "len")), ("expected", i32(e, lo(e, "len")))],
                                    ),
                                ),
                                at_seg(
                                    True,
                                    lambda ptr: RT(
                                        e,
                                        "iby_copy",
                                        e.mb.operator_add(ptr, lo(e, "start")),
                                        e.fld(e.v("__sv"), "data"),
                                        i32(e, lo(e, "len")),
                                    ),
                                ),
                            ),
                        ),
                    )
                    if write
                    else ret_code(e, S(e, e.seq()))
                ),
            ),
        ),
        p(
            "bits",
            e.seq(
                *seg_lets(e.v("__s")),
                e.let("sb", e.fld(e.v("__s"), "start_bit")),
                e.let("nb", e.fld(e.v("__s"), "bits")),
                e.let("msb", e.fld(e.v("__s"), "msb")),
                (
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__av", wrap(e, value, M(e, "t_u64"))),
                                e.if_only(
                                    e.not_(
                                        RT(
                                            e,
                                            "iby_fits",
                                            wrap(e, e.v("__av"), M(e, "t_i64")),
                                            i32(e, lo(e, "nb")),
                                            e.mb.as_(e.b(False), M(e, "t_i1")),
                                        )
                                    ),
                                    throw(
                                        e,
                                        "range",
                                        [("value", wrap(e, e.v("__av"), M(e, "t_i64"))), ("bits", i32(e, lo(e, "nb")))],
                                    ),
                                ),
                                at_seg(
                                    True,
                                    lambda ptr: RT(
                                        e,
                                        "iby_bits_set",
                                        ptr,
                                        i32(e, lo(e, "sb")),
                                        i32(e, lo(e, "nb")),
                                        e.mb.as_(lo(e, "msb"), M(e, "t_i1")),
                                        e.v("__av"),
                                    ),
                                ),
                            ),
                        ),
                    )
                    if write
                    else ret_code(e, S(e, e.seq()))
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
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            *info,
            e.let("mode", ib_call(e, "assign_mode", e.v("port"), e.v("write"))),
            e.if_only(e.eq(e.v("mode"), e.int_of(0)), ret_code(e, S(e, e.seq()))),
            e.if_only(e.eq(e.v("mode"), e.int_of(1)), e.if_else(e.v("write"), assign(True), assign(False))),
            # a derived producer that lost: its value must agree with the stored one
            e.let("netk", key(e, e.fld(e.v("net"), "uid"))),
            ret_code(
                e,
                S(
                    e,
                    e.if_only(
                        e.not_(
                            G(
                                e,
                                "gen_eq",
                                lo(e, "codec"),
                                lo(e, "netk"),
                                G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "port"), lo(e, "write")),
                                value,
                            )
                        ),
                        throw(e, "inconsistent"),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_eq",
        body(
            e,
            *args(e, "gen_eq", [("codec", codec_spec(e)), ("net", "net"), ("x", None), ("y", None)]),
            e.let("ref", ib_call(e, "ptype_ref", e.call_m(e.fld(e.v("net"), "type"), "get", e.int_of(0)))),
            e.match_of(
                e.call_m0(e.v("ref"), "view"),
                "__rv",
                fail_ret(e)(
                    e.cat(
                        e.s("inarybay-llvm: values of "),
                        e.call(e.lower(e.fld(e.v("tm"), "ref_text")), e.v("ref")),
                        e.s(" can't be compared (net "),
                        ib_call(e, "net_describe", e.v("net")),
                        e.s(")"),
                    ),
                ),
                *[
                    p(
                        tag,
                        ret_code(
                            e,
                            S(
                                e,
                                RT(
                                    e,
                                    "iby_bytes_eq",
                                    e.fld(graft(e, e.v("x")), "data"),
                                    e.fld(graft(e, e.v("x")), "len"),
                                    e.fld(graft(e, e.v("y")), "data"),
                                    e.fld(graft(e, e.v("y")), "len"),
                                ),
                            ),
                        ),
                    )
                    for tag in ["bytes", "string"]
                ],
                *[
                    p(tag, ret_code(e, S(e, e.eq(graft(e, e.v("x")), graft(e, e.v("y"))))))
                    for tag in ["int", "bool", "float"]
                ],
            ),
        ),
    )


def tops(e, top):
    """`gen_read_top((codec, scope, src, at))`: a top level scope's reader body: the input the bytes of the borrowed
    byte vec `src` from `at` (an `eof` error unless `at` is within it), the scope read, `{value, pos}` its value and
    where it ended; `gen_write_top((codec, scope, v))`: its writer's body (a procedure's too): the value `v` (a
    borrow) the root's binding, the scope written into its buffer, which is the result (a new owned byte vec);
    `gen_proc_read((codec, scope))` a procedure reader's body: the input
    its parameters `__data`, `__end` and `__pos0` (where it starts), its parameters bound by name (`root_name`)."""
    cf_impl(
        e,
        top,
        "gen_proc_read",
        body(
            e,
            *args(e, "gen_proc_read", [("codec", codec_spec(e)), ("scope", "scope")]),
            e.let("res_t", e.call_m(e.v("codec"), "result", e.v("scope"))),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__top",
                        e.seq(
                            e.let("__pos", e.v("__pos0")),
                            e.let("__x", G(e, "gen_scope", lo(e, "codec"), lo_key(e, "scope"), e.b(False))),
                            e.mb.return_to(
                                "__top", e.mb.as_(e.rec(p("value", e.v("__x")), p("pos", e.v("__pos"))), lo(e, "res_t"))
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_read_top",
        body(
            e,
            *args(e, "gen_read_top", [("codec", codec_spec(e)), ("scope", "scope"), ("src", None), ("at", None)]),
            e.let("res_t", e.call_m(e.v("codec"), "result", e.v("scope"))),
            # a position outside the source is the root node's eof error
            e.let(
                "nid",
                e.call_m(
                    e.v("codec"), "id_by", key(e, e.fld(e.fld(ib_call(e, "root_port", e.v("scope")), "node"), "uid"))
                ),
            ),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__top",
                        e.seq(
                            # the source's parts read straight off the borrowed parameter: binding the borrow
                            # would hold it for the whole body
                            e.let("__srcb", graft(e, e.v("src"))),
                            e.let("__data", e.fld(e.v("__srcb"), "data")),
                            e.let("__end", e.mb.as_(e.fld(e.v("__srcb"), "len"), M(e, "t_i32"))),
                            e.let("__pos", e.mb.as_(graft(e, e.v("at")), M(e, "t_i32"))),
                            e.if_only(
                                e.if_else(
                                    e.mb.operator_lt(e.v("__pos"), e.n(0)),
                                    e.mb.as_(e.b(True), M(e, "t_i1")),
                                    e.mb.operator_gt(e.v("__pos"), e.v("__end")),
                                ),
                                throw(e, "eof", [("needed", e.v("__pos"))], e.v("__pos")),
                            ),
                            e.let("__rbase", e.v("__pos")),
                            e.let("__x", G(e, "gen_scope", lo(e, "codec"), lo_key(e, "scope"), e.b(False))),
                            e.mb.return_to(
                                "__top", e.mb.as_(e.rec(p("value", e.v("__x")), p("pos", e.v("__pos"))), lo(e, "res_t"))
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_write_top",
        body(
            e,
            *args(e, "gen_write_top", [("codec", codec_spec(e)), ("scope", "scope"), ("v", None)]),
            e.let("rk", root_key(e, e.fld(ib_call(e, "net_of", ib_call(e, "root_port", e.v("scope"))), "uid"))),
            *bytes_lets(e),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__wt",
                        e.seq(
                            e.mb.bind_key(lo(e, "rk"), graft(e, e.v("v"))),
                            e.let("__buf", G(e, "gen_scope", lo(e, "codec"), lo_key(e, "scope"), e.b(True))),
                            e.mb.return_to("__wt", taken(e, e.v("__buf"), "btype")),
                        ),
                    ),
                ),
            ),
        ),
    )


def sugar(e, top):
    """`read((codec, prefix, src))`: the top level scope `prefix` read from the byte vec `src` (borrowed) from its
    start: the result `{value, pos}` (it throws the codec's error); `write((codec, prefix, v))`: the value `v`
    (taken) written: a new owned byte vec."""
    cf_impl(
        e,
        top,
        "read",
        body(
            e,
            *args(e, "inarybay_llvm.read", [("codec", codec_spec(e)), ("prefix", "str"), ("src", None)]),
            e.let("fn", e.call_m(e.v("codec"), "reader", e.v("prefix"))),
            e.let("bref", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "ref")),
            ret_code(
                e,
                S(e, e.call(lo(e, "fn"), e.tup(e.mb.as_(graft(e, e.v("src")), lo(e, "bref")), i32(e, e.n(0))))),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "write",
        body(
            e,
            *args(e, "inarybay_llvm.write", [("codec", codec_spec(e)), ("prefix", "str"), ("v", None)]),
            e.let("fn", e.call_m(e.v("codec"), "writer", e.v("prefix"))),
            e.let("vt", e.call_m(e.v("codec"), "wval", e.v("prefix"))),
            ret_code(e, S(e, e.call(lo(e, "fn"), e.mb.as_(graft(e, e.v("v")), lo(e, "vt"))))),
        ),
    )
