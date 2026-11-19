"""inarybay-dynamic.atz, part three: the code of scopes and nodes (the crate's generate_scope and each node's
generate_read / generate_write / generate_write_stream). See inarybay_dynamic.py for the module's description.

Writing runs in two phases, as in the crate: every node's value code in dependency order (a fixed range's bytes are
filled in place; a dynamic segment, a nested scope's output, is built in memory), then the serial nodes' segments
are streamed in order. The crate streams some nesting nodes straight into the output and patches sized lengths
after; those are its optimizations, and give the same bytes as the buffered form made here."""

from ..eco_mb import p
from ..target_mb import body, cast_value, code_t, graft, loc, unwrap_cve_m, xx
from .inarybay_dyn_gen import RT, cell_get, cell_set, codec_spec, throw
from .gen import cf_impl
from .iby_snip import G, S, args, ib_call, key, lo, lo_key, push_code, ret_code, seq_codes, up


def _l(e, n):
    return e.mb.as_(e.n(n), e.mb.types_long())


def _wl(e, x):
    return e.call_m(x, "wrap", e.mb.types_long())


def _wi(e, x):
    return e.call_m(x, "wrap", e.mb.types_int())


def _offset(e, st):
    return e.mb.field(st, e.s("offset"))


def _bump(e, st, n):
    return e.mb.set(_offset(e, st), e.mb.operator_add(_offset(e, st), n))


def _seg_slot(e, L, st, value):
    """In a snippet: the node's segment slot (`segk` bound) set to `value`."""
    return cell_set(e, st, lo(e, "segk"), value)


def _seg_get(e, L, st):
    return cell_get(e, st, lo(e, "segk"))


def _new_writer(e, L):
    return e.call(up(e, e.fld(e.v("writer"), "new")), e.rec(p("out", L.new_list(L.ubyte_t()))))


def _new_reader(e, bytes_):
    return e.call(
        up(e, e.fld(e.v("reader"), "new")), e.rec(p("bytes", bytes_), p("pos", e.int_of(0)), p("end_tail", e.int_of(0)))
    )


def _read_n(e, L, io, n, st):
    return e.match_of(
        e.call_m(io, "read", n),
        "__rb",
        None,
        p("some", e.v("__rb")),
        p(
            "none",
            throw(e, L, "eof", [("needed", n)], _offset(e, st)),
        ),
    )


def _host_port(e, var, name):
    """Host let: the node's port `name` as `var`."""
    return e.let(var, ib_call(e, "port_named", e.v("node"), e.s(name)))


def scopes(e, L, top):
    """`gen_init((codec, scope))`: a fresh state of the scope: every slot none, the offsets 0, the parent none, the
    fixups empty; `gen_scope((codec, scope, io, st, write))`: the scope's nodes' code in the pass's order (writing:
    the fixed ranges' buffers, the values, then the stream)."""
    ck = e.mb.types_constkey()
    er = lambda cv: e.eresult_ok(e.mb.types_cve(), cv)  # noqa: E731
    put = lambda k, cv: e.call_m(e.v("fields"), "put", e.tup(k, er(cv)))  # noqa: E731
    cf_impl(
        e,
        top,
        "gen_init",
        body(
            e,
            *args(e, "gen_init", [("codec", codec_spec(e)), ("scope", "scope")]),
            e.let("fields", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            put(key(e, e.s("offset")), S(e, e.int_of(0))),
            put(key(e, e.s("start")), S(e, e.int_of(0))),
            e.foreach(
                e.fld(e.v("scope"), "parent"),
                "__p",
                e.seq(
                    e.let("pst", e.call_m(e.v("codec"), "state", e.fld(e.v("__p"), "scope"))),
                    put(
                        key(e, e.s("parent")),
                        S(e, e.call_m(e.list_type(lo(e, "pst")), "new", e.tup())),
                    ),
                ),
            ),
            e.if_only(
                L.and_(ib_call(e, "is_stream_root", e.v("scope")), ib_call(e, "needs_seek", e.v("scope"))),
                put(key(e, e.s("fixups")), S(e, L.new_list(up(e, e.fld(e.v("fixup_r"), "type"))))),
            ),
            e.foreach(
                e.call_m(e.v("codec"), "slots_list", e.v("scope")),
                "__sl",
                e.seq(
                    e.let("__t", e.fld(e.v("__sl"), "type")),
                    put(e.fld(e.v("__sl"), "key"), S(e, e.call_m(e.list_type(lo(e, "__t")), "new", e.tup()))),
                ),
            ),
            # a fixed range's buffer exists from the state's start: when writing, a node of a nested scope (or the
            # nested scope's root, assigned before its nodes run) may write into it before the range's own turn
            e.foreach(
                e.fld(e.v("scope"), "nodes"),
                "__n",
                e.match_of(
                    e.fld(e.v("__n"), "kind"),
                    "__k",
                    e.seq(),
                    p(
                        "fixed_range",
                        e.seq(
                            e.let("__len", e.fld(e.v("__k"), "len")),
                            put(
                                L.call("slot_key", e.s("s"), e.fld(e.v("__n"), "uid")),
                                S(e, L.new_list(L.ubytes_t(), RT(e, "zeros", lo(e, "__len")))),
                            ),
                        ),
                    ),
                ),
            ),
            ret_code(
                e,
                unwrap_cve_m(
                    e,
                    cast_value(
                        e,
                        xx(e),
                        loc(e),
                        e.call_m(e.v("codec"), "state", e.v("scope")),
                        e.call(
                            e.eval_builtin("record_value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("fields", e.v("fields"))),
                        ),
                    ),
                ),
            ),
        ),
    )
    io = graft(e, e.v("io"))
    st = graft(e, e.v("st"))
    node_code = lambda fn: S(e, G(e, fn, lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "n"), io, st))  # noqa: E731
    cf_impl(
        e,
        top,
        "gen_scope",
        body(
            e,
            *args(
                e,
                "gen_scope",
                [("codec", codec_spec(e)), ("scope", "scope"), ("io", None), ("st", None), ("write", "bool")],
            ),
            e.let("codes", L.new_list(code_t(e))),
            e.if_else(
                e.v("write"),
                e.seq(
                    e.foreach(
                        ib_call(e, "order", e.v("scope"), L.true()),
                        "n",
                        push_code(e, "codes", node_code("gen_write_node")),
                    ),
                    e.foreach(
                        e.fld(e.v("scope"), "serial_nodes"), "n", push_code(e, "codes", node_code("gen_stream_node"))
                    ),
                    e.if_only(
                        L.and_(ib_call(e, "is_stream_root", e.v("scope")), ib_call(e, "needs_seek", e.v("scope"))),
                        push_code(
                            e,
                            "codes",
                            S(
                                e,
                                RT(
                                    e,
                                    "apply_fixups",
                                    io,
                                    e.mb.field(st, e.s("fixups")),
                                ),
                            ),
                        ),
                    ),
                ),
                e.foreach(
                    ib_call(e, "order", e.v("scope"), L.false()), "n", push_code(e, "codes", node_code("gen_read_node"))
                ),
            ),
            ret_code(e, seq_codes(e, e.v("codes"))),
        ),
    )


# --- shared pieces of the node generators (host side, in a constant function body with `codec`, `scope`, `node`,
# `io`, `st` bound) ---


class N:
    """The node generator's shorthands: `val(port_var)` and `assign(port_var, value, write)` are snippet calls of
    gen_val / gen_assign for a host-bound port; `nest_*` compose a nested scope run."""

    def __init__(self, e, L):
        self.e = e
        self.L = L
        self.io = graft(e, e.v("io"))
        self.st = graft(e, e.v("st"))

    def val(self, port_var, st=None, scope_var="scope"):
        e = self.e
        return G(e, "gen_val", lo(e, "codec"), lo_key(e, scope_var), lo_key(e, port_var), self.st if st is None else st)

    def assign(self, port_var, value, write, st=None, scope_var="scope"):
        e = self.e
        return G(
            e,
            "gen_assign",
            lo(e, "codec"),
            lo_key(e, scope_var),
            lo_key(e, port_var),
            self.st if st is None else st,
            value,
            e.b(bool(write)),
        )

    def nest_state(self, elem_var, init_var, offset=None):
        """Snippet statements binding `__st2`: a fresh state of the element scope, its parent this scope's state,
        its offsets this scope's offset (or `offset`)."""
        e = self.e
        off = _offset(e, self.st) if offset is None else offset
        return [
            e.let("__st2", graft(e, e.v(init_var))),
            e.push(e.mb.field(e.v("__st2"), e.s("parent")), self.st),
            e.mb.set(_offset(e, e.v("__st2")), off),
            e.mb.set(e.mb.field(e.v("__st2"), e.s("start")), off),
        ]

    def nest_write_state(self, init_var):
        """Writing: a fresh state of the element scope with this scope's as its parent (offsets 0: the element
        writes into its own buffer)."""
        e = self.e
        return [
            e.let("__st2", graft(e, e.v(init_var))),
            e.push(e.mb.field(e.v("__st2"), e.s("parent")), self.st),
        ]

    def run(self, elem_var, io, write):
        e = self.e
        return G(e, "gen_scope", lo(e, "codec"), lo_key(e, elem_var), io, e.v("__st2"), e.b(bool(write)))

    def elem_val(self, elem_var, port_var):
        return self.val(port_var, st=self.e.v("__st2"), scope_var=elem_var)


def elem_lets(e, L, elem_expr):
    """Host lets for a nested scope: `elem`, its `init` code, its root port `rp`, `pst` (this scope's state type)."""
    return [
        e.let("elem", elem_expr),
        e.let("init", S(e, G(e, "gen_init", lo(e, "codec"), lo_key(e, "elem")))),
        e.let("rp", ib_call(e, "root_port", e.v("elem"))),
        e.let("pst", e.call_m(e.v("codec"), "state", e.v("scope"))),
    ]


def first_elem(e):
    return e.call_m(e.fld(e.v("node"), "element"), "get", e.int_of(0))


def node_prelude(e, L, label):
    return [
        *args(
            e,
            label,
            [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("io", None), ("st", None)],
        ),
        e.let("nid", e.fld(e.v("node"), "id")),
        e.let("pname", e.fld(e.v("node"), "id")),
        e.let("g", e.call_m0(e.v("codec"), "graph")),
        e.let("segk", L.call("slot_key", e.s("s"), e.fld(e.v("node"), "uid"))),
    ]


def ctx_value(e, L, st, writing):
    return e.mb.as_(
        e.rec(
            p("node", lo(e, "nid")),
            p("offset", _offset(e, st)),
            p("writing", L.true() if writing else L.false()),
        ),
        up(e, e.fld(e.v("ctx_r"), "type")),
    )


def tuple_cv(e, L, ports_expr, st_cv):
    """Host: the cve of the ports' values: the value itself for one port, a tuple for several, `()` for none."""
    ck = e.mb.types_constkey()
    return e.mb.labeled(
        "__tv",
        e.seq(
            e.let("__ps", ports_expr),
            e.if_only(
                e.eq(L.length(e.v("__ps")), e.int_of(0)),
                e.mb.return_to("__tv", S(e, e.tup())),
            ),
            e.if_only(
                e.eq(L.length(e.v("__ps")), e.int_of(1)),
                e.seq(
                    e.let("__p0", L.first(e.v("__ps"))),
                    e.mb.return_to(
                        "__tv",
                        S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "__p0"), graft(e, st_cv))),
                    ),
                ),
            ),
            e.let("__parts", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            e.let("__i", e.int_of(0)),
            e.foreach(
                e.v("__ps"),
                "__pi",
                e.seq(
                    e.let(
                        "__cv",
                        S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "__pi"), graft(e, st_cv))),
                    ),
                    e.call_m(
                        e.v("__parts"),
                        "put",
                        e.tup(
                            e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("__i"), "wrap", e.mb.types_long())),
                            e.eresult_ok(e.mb.types_cve(), e.v("__cv")),
                        ),
                    ),
                    e.incr(e.v("__i")),
                ),
            ),
            e.mb.return_to(
                "__tv",
                e.call(
                    e.eval_builtin("record_value"), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("fields", e.v("__parts")))
                ),
            ),
        ),
    )


def record_cv(e, L, pairs):
    """Host: the cve of a record over named cves (`pairs`: (name, host cve expression))."""
    ck = e.mb.types_constkey()
    stmts = [e.let("__rf", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve())))]
    for name, cv in pairs:
        stmts.append(e.call_m(e.v("__rf"), "put", e.tup(key(e, e.s(name)), e.eresult_ok(e.mb.types_cve(), cv))))
    return e.mb.labeled(
        "__rc",
        e.seq(
            *stmts,
            e.mb.return_to(
                "__rc",
                e.call(
                    e.eval_builtin("record_value"), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("fields", e.v("__rf")))
                ),
            ),
        ),
    )
