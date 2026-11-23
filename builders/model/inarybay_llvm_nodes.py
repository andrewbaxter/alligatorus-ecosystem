"""inarybay-llvm.atz, part three: each node's code, `gen_node((codec, scope, node, pass))` (the pass reading,
writing's value phase or its stream phase), and the argument records of a node's function (`gen_args`) and the
spreading of a writing function's result over the node's inputs (`gen_results`, `gen_spread`). See
inarybay_llvm.py for the module's description.

Reading, a node's code reads the input at `__pos` (the region ends at `__end`; `__rbase` is where the stream root's
region starts, `__tail` how far before its end a positioned region reached, where the root is isolated); writing,
the value phase makes each serial node's segment (or nothing, when the stream phase writes the value itself) and the
stream phase appends the segments to `__out` (regions placed at a position go to the stream root's fixups, `__fx`).
A written value is bound only as a borrow (cast to its borrow type): the in-place use of an owned field or element is
not bindable.
"""

from ..eco_mb import p
from ..target_mb import (
    and_b,
    asp_iface,
    is_equal,
    a,
    bim,
    body,
    code_t,
    composite_parts,
    const_eval_in,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_type,
    cve_value,
    fail_err,
    fn_def,
    fn_fails,
    fn_impl,
    graft,
    hf_rec,
    key_str,
    loc,
    lookup,
    must_ok,
    record_target,
    set_func,
    ty_desc,
    unwrap_cve_m,
    value_type,
    xx,
)
from .gen import by_constv, cf_impl
from .iby_snip import (
    G,
    S,
    args,
    ib,
    ib_call,
    key,
    lo,
    lo_key,
    object_read,
    push_code,
    ret_code,
    seq_codes,
    up,
    with_len,
)
from .inarybay_llvm_gen import (
    READ,
    WRITE,
    LIB,
    M,
    RT,
    assign_does,
    bytes_lets,
    bytes_new,
    codec_spec,
    copy_bytes,
    field,
    i32,
    is_byte_vec,
    position,
    root_key,
    slot_key,
    state,
    state_key,
    stop_key,
    taken,
    throw,
    tm_ref,
    tml,
    trap,
    usize,
    wrap,
)
from .inarybay_llvm_rt import FIXUP_HEAD

# gen_args modes: what the node's function is called for
ARG_MODES = {
    "call_read": 0,
    "call_write": 1,
    "serial_read": 2,
    "serial_write": 3,
    "custom_read": 4,
    "custom_write": 5,
    "derive": 6,
    "check": 7,
    "computed_check": 8,
    "computed_compute": 9,
    "derive_write": 10,
}


def tag_key(e, uid):
    """The name of the binding an enum's default variant reads its tag from, by the tag node's uid (host)."""
    return key(e, e.cat(e.s("__iby_tag"), e.call(e.eval_builtin("constkey_canonical"), key(e, uid))))


def _true(e):
    return e.mb.as_(e.b(True), M(e, "t_i1"))


def _false(e):
    return e.mb.as_(e.b(False), M(e, "t_i1"))


def _hb(e, x):
    """A host boolean."""
    return e.mb.as_(e.b(x), e.mb.types_bool())


def _port(e, var, name):
    return e.let(var, ib_call(e, "port_named", e.v("node"), e.s(name)))


def _V(e, port_var, write):
    return G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, port_var), e.b(bool(write)))


def _VR(e, port_var, ref_var):
    """Writing: the port's value lent as the type the host local `ref_var` holds (`_lend_lets`)."""
    return e.mb.as_(_V(e, port_var, True), lo(e, ref_var))


def _TK(e, port_var):
    return G(e, "gen_take", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, port_var))


def _A(e, port_var, value, write):
    """Snippet: `value` assigned to the port in the pass."""
    return G(e, "gen_assign", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, port_var), value, e.b(bool(write)))


def _type_lets(e, port_var, bind):
    """Host lets: the type of the port's net's value as `bind`, its ref as `bind_ref`."""
    return [
        e.let(bind + "_net", ib_call(e, "net_of", e.v(port_var))),
        e.let(bind + "_ref", ib_call(e, "ptype_ref", e.call_m(e.fld(e.v(bind + "_net"), "type"), "get", e.int_of(0)))),
        e.let(bind, e.call_m0(e.call_m(e.v("codec"), "info", e.v(bind + "_net")), "type")),
    ]


def _lend_lets(e, port_var, bind):
    """Host lets: `_type_lets`, and the type the port's value is lent as (`bind_b`: the net's `lent`, one type per net:
    inarybay_llvm_gen.build)."""
    return [
        *_type_lets(e, port_var, bind),
        e.let(bind + "_b", e.call_m0(e.call_m(e.v("codec"), "info", e.v(bind + "_net")), "lent")),
    ]


def _len_lets(e, port_var):
    """Host lets for a length port: its assignment `lmode`, its int's type `lt`, `lsigned` and `lbits`, and `lvbits`,
    the bits a value of it has (its width less the sign bit when signed)."""
    panic = e.mb.panic(e.s("inarybay-llvm: a length that is not an integer"))
    return [
        e.let("lmode", ib_call(e, "assign_mode", e.v(port_var), _hb(e, True))),
        *_int_lets(e, port_var, panic),
    ]


def _int_lets(e, port_var, panic):
    """Host lets for an int port (`panic` when it is not an int): its type `lt`, `lsigned`, `lbits` and `lvbits` (the
    bits a value of it has: its width less the sign bit when signed)."""
    view = e.call_m0(e.v("lt_ref"), "view")
    return [
        *_type_lets(e, port_var, "lt"),
        e.let("lsigned", e.match_of(view, "__li", panic, p("int", e.fld(e.v("__li"), "signed")))),
        e.let("lbits", e.match_of(view, "__li", panic, p("int", e.fld(e.v("__li"), "bits")))),
        e.let("lvbits", e.if_else(e.v("lsigned"), e.mb.operator_sub(e.v("lbits"), e.int_of(1)), e.v("lbits"))),
    ]


def _checked_len(e, n_expr):
    """Snippet statements assigning the length `n_expr` (a usize) to the port `p_len` (`_len_lets` bound): the one
    conversion of a length to a length field, a range error when it does not fit the port's integer (its `lvbits`;
    the wrap of a usize to u64 widens on every triple, so it is exact)."""
    return [
        e.let("__ln", wrap(e, n_expr, M(e, "t_u64"))),
        e.if_only(
            e.not_(RT(e, "iby_fits_u", e.v("__ln"), i32(e, lo(e, "lvbits")))),
            throw(e, "range", [("value", wrap(e, e.v("__ln"), M(e, "t_i64"))), ("bits", i32(e, lo(e, "lbits")))]),
        ),
        e.let("__lv", wrap(e, e.v("__ln"), lo(e, "lt"))),
        _A(e, "p_len", e.v("__lv"), True),
    ]


def _eof_check(e, n_expr):
    """Snippet: an eof error when fewer than `n_expr` (a usize binding or constant: `_count`) bytes remain in the
    region."""
    return e.if_only(
        e.mb.operator_lt(e.mb.operator_sub(e.v("__end"), e.v("__pos")), n_expr),
        throw(e, "eof", [("needed", n_expr)], e.v("__pos")),
    )


def _count_lets(e, cvar, value, port_var, write=False):
    """Host lets: `cvar`, the code of the count or position `value` (an integer read from the input, yielded by a
    node function or, `write`, the value of a position field written) as a usize, grafted where it is used: the one
    conversion of a count field to a usize. The int port `port_var` (None: a node function's count, its width not
    the codec's) unsigned of at most 32 bits widens losslessly on every triple (`as`); any other is checked: a
    `range` error (`bits` usize's width) unless it is 0 or more and fits a usize (and an i64), so no count is
    negative or wrapped where it is used (reading, at `__pos`)."""
    checked = S(e, _checked_count(e, value, write))
    if port_var is None:
        return [e.let(cvar, checked)]
    panic = e.mb.panic(e.s("inarybay-llvm: a count that is not an integer"))
    widens = and_b(e, e.not_(e.v("lsigned")), e.mb.operator_le(e.v("lbits"), e.int_of(32)))
    return [*_int_lets(e, port_var, panic), e.let(cvar, e.if_else(widens, S(e, usize(e, value)), checked))]


def _checked_count(e, value, write):
    """Snippet: the count `value` as a usize, checked (`_count_lets`)."""
    w = e.v("__cw")
    bits = i32(e, M(e, "usize_bits"))
    return _valued(
        e,
        "__cnt",
        e.let("__cw", wrap(e, value, M(e, "t_i64"))),
        e.if_only(
            e.not_(
                e.if_else(
                    e.mb.operator_lt(w, e.n(0)),
                    _false(e),
                    RT(e, "iby_fits_u", wrap(e, w, M(e, "t_u64")), bits),
                )
            ),
            throw(e, "range", [("value", w), ("bits", bits)], None if write else e.v("__pos")),
        ),
        wrap(e, w, M(e, "t_usize")),
    )


def _count(e, bind, cvar):
    """Snippet: `bind` (a usize) bound to the count `_count_lets` made as `cvar`."""
    return e.let(bind, graft(e, e.v(cvar)))


def _bump(e, n_expr):
    return e.mb.set(e.v("__pos"), e.mb.operator_add(e.v("__pos"), n_expr))


def _here(e):
    return e.mb.operator_add(e.v("__data"), e.v("__pos"))


def _seg_set(e, value):
    """Snippet: the bytes of `value` (a byte vec) appended to the node's segment (a field of the writing state, empty
    until then)."""
    return e.call(e.fld(field(e, state(e), "ssk"), "extend"), e.call(e.fld(value, "slice"), e.tup()))


def _seg_stream(e):
    """Snippet: the node's segment appended to the scope's output."""
    return _extend(e, field(e, state(e), "ssk"))


def _extend(e, value):
    """Snippet: the bytes of the byte vec `value` (a borrow or a binding) appended to the scope's output."""
    return e.call(e.fld(e.v("__out"), "extend"), e.call(e.fld(value, "slice"), e.tup()))


def _run(e, elem_var, write):
    """Snippet: the nested scope `elem_var` run: its block's value (reading: its root; writing: its buffer)."""
    return G(e, "gen_scope", lo(e, "codec"), lo_key(e, elem_var), e.b(bool(write)))


def _root_port(e, elem_var, port_var):
    """Host, writing: the nested scope's root is the value of the port `port_var` of the node's scope (codec
    `rport`)."""
    return e.call_m(
        e.call_m0(e.v("codec"), "rport"),
        "put",
        e.tup(
            key(e, e.fld(e.v(elem_var + "_rnet"), "uid")),
            e.list_new(e.mb.types_constkey(), key(e, e.fld(e.v("scope"), "uid")), key(e, e.fld(e.v(port_var), "uid"))),
        ),
    )


def _box_has(e, net_expr):
    """Host: whether a holder of the net's value stores it as a box (codec `boxes`: the graph boxes its named type)."""
    return e.call_m(e.call_m0(e.v("codec"), "boxes"), "has", key(e, e.fld(net_expr, "uid")))


def _boxed(e, net_expr, x):
    """Snippet: the value `x` of the net (the type itself) moved into a fresh box (themodel-llvm `box`), as its
    holder stores it; the net's handle and the graph lowered in."""
    k = key(e, e.fld(net_expr, "uid"))
    return e.call(
        up(e, e.fld(e.v("tml"), "box")),
        e.tup(
            e.lower(e.call_m0(e.v("codec"), "graph")),
            e.lower(e.call_m(e.call_m0(e.v("codec"), "boxes"), "get", k)),
            x,
        ),
    )


def _unboxed(e, net_expr, x):
    """Snippet: the value a holder stores as the box `x` (the net's), in place: the box's element as the one type the
    net's value is lent as (its netinfo's `lent`: a borrow of it when it drops), which a payload binding holds."""
    lent = e.call_m0(e.call_m(e.v("codec"), "info", net_expr), "lent")
    return e.mb.as_(e.call(e.fld(x, "get"), e.tup()), e.lower(lent))


def _elem_lets(e, elem_expr, var="elem"):
    """Host lets: the nested scope `var`, its root port `var_rp` and net `var_rnet`, its root's binding name `var_rk`
    (writing, a match binds the payload by it), its root's ref `var_ref` and type `var_t`."""
    return [
        e.let(var, elem_expr),
        e.let(var + "_rp", ib_call(e, "root_port", e.v(var))),
        e.let(var + "_rnet", ib_call(e, "net_of", e.v(var + "_rp"))),
        e.let(var + "_rk", root_key(e, e.fld(e.v(var + "_rnet"), "uid"))),
        e.let(var + "_ref", ib_call(e, "ptype_ref", e.call_m(e.fld(e.v(var + "_rnet"), "type"), "get", e.int_of(0)))),
        e.let(var + "_t", e.call_m0(e.call_m(e.v("codec"), "info", e.v(var + "_rnet")), "type")),
    ]


def _first_elem(e):
    return e.call_m(e.fld(e.v("node"), "element"), "get", e.int_of(0))


def _info(e, name, ref_expr, bind):
    """Host let: themodel-llvm's `name` info (`list_of`, `option_of`) of `ref_expr` as `bind`."""
    return e.let(
        bind,
        tml(
            e,
            name,
            p("xx", xx(e)),
            p("loc", loc(e)),
            p("graph", e.v("gr")),
            p("ref", ref_expr),
        ),
    )


def _make(e, payload):
    """In a snippet: the union value of the variant `vh` over `payload` (themodel-llvm's `make`)."""
    return e.call(up(e, e.fld(e.v("tml"), "make")), e.tup(lo(e, "gr"), lo(e, "vh"), payload))


def _valued(e, label, *stmts):
    """A block yielding its last element (an `if` or `match` arm: a sequence ending in a value yields nothing)."""
    return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))


def lit_lets(e, which):
    """Host lets (`node`, `codec` bound): `lit_p`, the data dependency (a constant byte array of the module) holding
    a literal of the node: its own (`which` -1: a delimiter, a signature, a constant's text or bytes) or the tag of
    its variant `which` (an enum's), one dependency per literal of the codec (`codec.lits`, by the node and the
    index); `lit_n`, its length (`lit_dep`, a function of its own: inlined at every literal site it made `gen_node`'s
    body too large for one JVM method). Generated code reads it in place (`lit_ptr`, `lit_len`): no literal is built
    at run time."""
    return [
        e.let("__ld", e.call(e.lower(e.v("lit_dep")), e.tup(e.v("codec"), e.v("node"), which))),
        e.let("lit_p", e.mb.field(e.v("__ld"), e.n(0))),
        e.let("lit_n", e.mb.field(e.v("__ld"), e.n(1))),
    ]


def lit_fn(e, top):
    """`lit_dep((codec, node, which))`: the data dependency holding the node's literal `which` (lit_lets) and its
    length, made once per literal of the codec (`codec.lits`)."""
    ub = e.mb.builtin("types", "ubyte")
    canon = lambda k: e.call(e.eval_builtin("constkey_canonical"), key(e, k))  # noqa: E731
    lits = e.call_m0(e.v("codec"), "lits")

    def constv_bytes(tv):
        return e.match_of(
            tv,
            "__lc",
            e.mb.panic(e.s("inarybay-llvm: a literal that is not text or bytes")),
            p(
                "str",
                e.foreach(
                    e.call(e.mb.eval_str_utf8(), e.fld(e.v("__lc"), "v")),
                    "__sb",
                    e.push(e.fld(e.v("lit"), "v"), e.call_m(e.v("__sb"), "wrap", ub)),
                ),
            ),
            p("bytes", e.mb.set(e.fld(e.v("lit"), "v"), e.fld(e.v("__lc"), "v"))),
        )

    set_func(
        e,
        top,
        "inarybay_llvm",
        "lit_dep",
        e.tup(e.fld(e.v("codec"), "type"), ib(e, "types", "node"), e.mb.types_int()),
        e.tup(e.mb.eval_value(), e.mb.types_int()),
        e.seq(
            e.let("codec", e.mb.field(e.v("arg"), e.n(0))),
            e.let("node", e.mb.field(e.v("arg"), e.n(1))),
            e.let("lit", e.rec(p("v", e.list_new(ub)))),
            e.let("lit_w", e.mb.field(e.v("arg"), e.n(2))),
            e.if_else(
                e.mb.operator_lt(e.v("lit_w"), e.int_of(0)),
                e.match_of(
                    e.fld(e.v("node"), "kind"),
                    "__lk",
                    e.mb.panic(e.s("inarybay-llvm: a node without a literal")),
                    p("delimited_bytes", e.mb.set(e.fld(e.v("lit"), "v"), e.fld(e.v("__lk"), "delimiter"))),
                    p("scan_back", e.mb.set(e.fld(e.v("lit"), "v"), e.fld(e.v("__lk"), "signature"))),
                    p("const_", constv_bytes(e.fld(e.v("__lk"), "value"))),
                ),
                constv_bytes(e.fld(e.call_m(e.fld(e.v("node"), "variants"), "get", e.v("lit_w")), "tag")),
            ),
            e.let("lit_n", e.fld(e.fld(e.v("lit"), "v"), "len")),
            e.let(
                "lit_k",
                key(
                    e, e.cat(e.s("l"), canon(e.fld(e.v("node"), "uid")), e.s("/"), e.call_m0(e.v("lit_w"), "to_string"))
                ),
            ),
            e.if_only(
                e.not_(e.call_m(lits, "has", e.v("lit_k"))),
                e.seq(
                    e.let("lit_vs", e.list_new(e.mb.types_int())),
                    e.foreach(
                        e.fld(e.v("lit"), "v"),
                        "__lb",
                        e.push(e.v("lit_vs"), e.call_m(e.v("__lb"), "wrap", e.mb.types_int())),
                    ),
                    e.call_m(
                        lits,
                        "put",
                        e.tup(
                            e.v("lit_k"),
                            e.call(
                                e.lower(e.fld(e.v("lib"), "data_dep")),
                                e.rec(
                                    p("name", e.cat(e.s("iby_lit_"), e.fld(e.v("node"), "id"))),
                                    p("elem", e.lower(e.v("t_u8"))),
                                    p("values", e.v("lit_vs")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.tup(e.call_m(lits, "get", e.v("lit_k")), e.v("lit_n"))),
        ),
    )


def _lits(e, kind, which):
    """Host lets of the constant's literal (`lit_lets`) when its kind holds one (text or bytes)."""
    return lit_lets(e, which) if kind in ("str", "bytes") else []


def lit_ptr(e):
    """Snippet: the pointer to the literal's bytes (`lit_lets` bound)."""
    return e.call(lo(e, "lit_p"), e.tup())


def lit_len(e):
    """Snippet: the literal's length, a usize (`lit_lets` bound)."""
    return usize(e, lo(e, "lit_n"))


def _append(e, vec, ptr, n):
    """Snippet statements appending the `n` bytes at `ptr` to the byte vec `vec` (a place)."""
    return [
        e.let("__ao", e.fld(vec, "len")),
        e.call(e.fld(vec, "zeroed"), e.mb.operator_add(e.v("__ao"), n)),
        RT(e, "iby_copy", e.mb.operator_add(e.mb.field(vec, M(e, "vec_data_key")), e.v("__ao")), ptr, n),
    ]


def _const_cond(e, kind, value):
    """Snippet: whether `value` (a snippet expression of the constant's type: a byte vec for text and bytes) equals
    the constant (`tvv` host local; text and bytes: the literal `lit_lets` bound)."""
    if kind == "int":
        return e.eq(wrap(e, value, M(e, "t_i64")), e.mb.as_(lo(e, "tvv"), M(e, "t_i64")))
    if kind == "bool":
        return e.eq(value, e.mb.as_(lo(e, "tvv"), M(e, "t_i1")))
    return _valued(
        e,
        "__cc",
        e.let("__cx", value),
        RT(
            e,
            "iby_bytes_eq",
            e.mb.field(e.v("__cx"), M(e, "vec_data_key")),
            e.fld(e.v("__cx"), "len"),
            lit_ptr(e),
            lit_len(e),
        ),
    )


def _const_value(e, kind, type_var):
    """Snippet: the constant as a value of the type bound as `type_var` (text and bytes: a new owned byte vec, a copy
    of the literal `lit_lets` bound: the value is stored)."""
    if kind == "int":
        return e.mb.as_(lo(e, "tvv"), lo(e, type_var))
    if kind == "bool":
        return e.mb.as_(lo(e, "tvv"), M(e, "t_i1"))
    return _valued(e, "__cv", *copy_bytes(e, "__cvb", lit_ptr(e), lit_len(e)), taken(e, e.v("__cvb"), "btype"))


def _loop(e, label, cond, *stmts):
    """In a snippet: `stmts` while `cond` holds, in a block labeled `label`."""
    return e.mb.labeled(
        label, e.foreach(LIB(e, "loop"), "_", e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts))
    )


def _host_loop(e, label, cond, *stmts):
    return e.mb.labeled(label, e.mb.loop(e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts)))


def fn_eval(e, top):
    """The host function `node_fn{xx, loc, fn, fa}` (failing; declared and defined here, before the bodies lowering it):
    the code value of a node function `fn` (the schema's `value`: a staged body, a `types.expr`, iby_llvm_fns; anything
    else is a compile error) applied to the code value `fa` of its argument record. The body is evaluated in a scope
    nested in the generator's where each field of the record is bound under its key through its type's bind aspect (as
    `eval.scope_with`: pushed on the generator's scope, so the body's branches fork and merge every live binding
    together and the tracker's generations stay one chain; a field that is the constant `()`, the `context` or
    `inputs` of a node without ports, binds as an empty composite); the result's code is the record's, the bindings',
    the body's and the bindings' drops (a lent value's borrow is released) in order, its value the body's (none for a
    statement body)."""
    ck = e.mb.types_constkey()
    cve_t = e.mb.types_cve()
    fn_def(
        e,
        top,
        "inarybay_llvm",
        "node_fn",
        e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc()), p("fn", e.mb.eval_value()), p("fa", cve_t)),
        cve_t,
    )
    fn_fails(e, "node_fn")
    fn_impl(
        e,
        top,
        "node_fn",
        body(
            e,
            e.let("fnk", lookup(e, xx(e), value_type(e, a(e, "fn")), asp_iface(e, "const_dynamic"))),
            e.if_only(
                e.not_(
                    and_b(
                        e,
                        e.fld(e.v("fnk"), "is_some"),
                        is_equal(
                            e,
                            xx(e),
                            e.mb.types_expr(),
                            bim(e, asp_iface(e, "const_dynamic"), "dynamic_form", e.fld(e.v("fnk"), "value"), xx(e)),
                        ),
                    )
                ),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("node function: the schema's function must be a staged body (types.expr), not "),
                        ty_desc(e, value_type(e, a(e, "fn"))),
                    ),
                ),
            ),
            e.let("fnx", e.call(e.eval_builtin("expr_cell"), a(e, "fn"))),
            e.let("parts", composite_parts(e, a(e, "fa"), "record")),
            e.let("entries", e.map_new(ck, e.mb.eval_binding())),
            e.let("codes", e.list_new(code_t(e), cve_code(e, a(e, "fa")))),
            e.foreach(
                e.v("parts"),
                "en",
                e.seq(
                    e.let("pcv", must_ok(e, e.fld(e.v("en"), "value"))),
                    e.let("pb", lookup(e, xx(e), cve_type(e, e.v("pcv")), e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("pb"), "is_some")),
                        fail_err(
                            e,
                            loc(e),
                            e.cat(
                                e.s("node function: the argument "),
                                key_str(e, e.fld(e.v("en"), "key")),
                                e.s(" cannot be bound: "),
                                ty_desc(e, cve_type(e, e.v("pcv"))),
                            ),
                        ),
                    ),
                    e.let(
                        "br",
                        must_ok(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                e.fld(e.v("pb"), "value"),
                                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("pcv"))),
                            ),
                        ),
                    ),
                    e.push(e.v("codes"), e.fld(e.v("br"), "code")),
                    e.call_m(e.v("entries"), "put", e.tup(e.fld(e.v("en"), "key"), e.fld(e.v("br"), "binding"))),
                ),
            ),
            # the body runs in the generator's own scope with the arguments pushed, then dropped and popped
            # (`eval.scope_with`: forks and merges inside the body move every binding of the scope together, so
            # the tracker's generations stay one chain; a lent value's borrow ends with its binding)
            e.let(
                "r",
                must_ok(
                    e,
                    e.call(
                        e.eval_builtin("scope_with"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("entries", e.v("entries")), p("staged", e.v("fnx"))),
                    ),
                ),
            ),
            e.push(e.v("codes"), cve_code(e, e.v("r"))),
            e.let(
                "code",
                must_ok(
                    e,
                    bim(
                        e,
                        e.mb.eval_target(),
                        "seq",
                        e.fld(xx(e), "target"),
                        e.rec(p("loc", loc(e)), p("entries", e.v("codes"))),
                    ),
                ),
            ),
            e.ret(
                e.if_else(
                    cve_has(e, e.v("r")),
                    cv_of(e, e.v("code"), cve_value(e, e.v("r"))),
                    cv_no(e, e.v("code")),
                )
            ),
        ),
    )


def _fn_lets(e, fn_var, fn_expr, mode):
    """Host statements binding the node's function `fn_var` (`fn_expr`: the schema's value, a staged body: a constant
    `types.expr`, iby_llvm_fns) and `__fv`, its code value over the argument record of `mode` (`node_fn`,
    `fn_eval`)."""
    return [
        e.let(fn_var, fn_expr),
        e.let(
            "__fv",
            unwrap_cve_m(
                e,
                hf_rec(
                    e,
                    "node_fn",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("fn", e.v(fn_var)),
                    p(
                        "fa",
                        S(
                            e,
                            G(
                                e,
                                "gen_args",
                                lo(e, "codec"),
                                lo_key(e, "scope"),
                                lo_key(e, "node"),
                                e.n(ARG_MODES[mode]),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _fn_call(e, fn_var, mode):
    """Snippet: the node's function called with the argument record of `mode`: a procedure (`call_*`: an llvm
    dependency, the host local `fn_var`) is called in the code; any other node function's code (`__fv`, `_fn_lets`)
    is spliced."""
    if mode in ("call_read", "call_write"):
        return e.call(
            lo(e, fn_var),
            G(e, "gen_args", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "node"), e.n(ARG_MODES[mode])),
        )
    return graft(e, e.v("__fv"))


def _results(e, res):
    """Snippet: a writing function's result spread over the node's inputs."""
    return G(e, "gen_results", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "node"), res)


def node(e, top):
    """`gen_node((codec, scope, node, pass))`: the node's code in the pass; the read and write passes each dispatch
    in a constant function of their own (`gen_node_read`, `gen_node_write`: one function holding every arm is too
    large a JVM method)."""
    lit_fn(e, top)
    nothing = ret_code(e, S(e, e.seq()))

    def dispatch(arms):
        return e.match_of(e.fld(e.v("node"), "kind"), "__k", nothing, *[p(tag, b) for tag, b in arms])

    def lets(label):
        return [
            *args(
                e,
                label,
                [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("pass", "int")],
            ),
            e.let("nid", e.call_m(e.v("codec"), "id_by", key(e, e.fld(e.v("node"), "uid")))),
            e.let("gr", e.call_m0(e.v("codec"), "graph")),
            e.let("stk", state_key(e, e.fld(e.v("scope"), "uid"))),
            e.let("ssk", slot_key(e, "s", e.fld(e.v("node"), "uid"))),
            e.let("spk", slot_key(e, "p", e.fld(e.v("node"), "uid"))),
            *bytes_lets(e),
            e.let("bref", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "ref")),
            e.let("bmut", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "mut")),
        ]

    def delegate(name):
        # a constant function of the same (unfinished) set is called through its `func_impl`
        return e.ret(
            e.call(
                e.lower(e.fld(e.v(name + "_b"), "func_impl")),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("argument", a(e, "argument"))),
            )
        )

    cf_impl(e, top, "gen_node_read", body(e, *lets("gen_node_read"), dispatch(_read_arms(e))))
    cf_impl(e, top, "gen_node_write", body(e, *lets("gen_node_write"), dispatch(_write_arms(e))))
    cf_impl(
        e,
        top,
        "gen_node",
        body(
            e,
            *lets("gen_node"),
            e.if_only(e.eq(e.v("pass"), e.int_of(READ)), delegate("gen_node_read")),
            e.if_only(e.eq(e.v("pass"), e.int_of(WRITE)), delegate("gen_node_write")),
            dispatch(_stream_arms(e)),
        ),
    )


# --- reading ---


def _read_arms(e):
    k = e.v("__k")
    S_ = lambda *stmts: ret_code(e, S(e, e.seq(*stmts)))  # noqa: E731
    return [
        (
            "fixed_range",
            e.seq(
                e.let("len", e.fld(k, "len")),
                S_(
                    _eof_check(e, usize(e, lo(e, "len"))),
                    e.mb.set(field(e, state(e), "spk"), e.v("__pos")),
                    _bump(e, usize(e, lo(e, "len"))),
                ),
            ),
        ),
        (
            "align",
            e.seq(
                e.let("al", e.fld(k, "alignment")),
                e.let("sh", e.fld(k, "shift")),
                S_(
                    e.let("__pad", _pad(e, e.mb.operator_sub(e.v("__pos"), e.v("__start")))),
                    _eof_check(e, e.v("__pad")),
                    _bump(e, e.v("__pad")),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                *_count_lets(e, "__cn", _V(e, "p_len", False), "p_len"),
                S_(
                    _count(e, "__n", "__cn"),
                    _eof_check(e, e.v("__n")),
                    *copy_bytes(e, "__b", _here(e), e.v("__n")),
                    _bump(e, e.v("__n")),
                    _A(e, "p_out", e.v("__b"), False),
                ),
            ),
        ),
        (
            "delimited_bytes",
            e.seq(
                _port(e, "p_out", "output"),
                *lit_lets(e, e.int_of(-1)),
                S_(
                    e.let(
                        "__i",
                        e.match_of(
                            RT(
                                e,
                                "iby_find",
                                _here(e),
                                e.mb.operator_sub(e.v("__end"), e.v("__pos")),
                                lit_ptr(e),
                                lit_len(e),
                            ),
                            "__fi",
                            None,
                            p("some", e.v("__fi")),
                            p("none", throw(e, "unterminated", (), e.v("__pos"))),
                        ),
                    ),
                    *copy_bytes(e, "__b", _here(e), e.v("__i")),
                    _bump(e, e.mb.operator_add(e.v("__i"), lit_len(e))),
                    _A(e, "p_out", e.v("__b"), False),
                ),
            ),
        ),
        (
            "remaining_bytes",
            e.seq(
                _port(e, "p_out", "output"),
                S_(
                    *copy_bytes(e, "__b", _here(e), e.mb.operator_sub(e.v("__end"), e.v("__pos"))),
                    e.mb.set(e.v("__pos"), e.v("__end")),
                    _A(e, "p_out", e.v("__b"), False),
                ),
            ),
        ),
        ("varint", _varint_read(e, k)),
        ("array", _array_read(e, k)),
        ("enum_", _enum_read(e)),
        (
            "enum_tag",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("tgk", tag_key(e, e.fld(e.v("node"), "uid"))),
                S_(e.let("__tg", e.mb.scope_use_key(lo(e, "tgk"))), _A(e, "p_out", e.v("__tg"), False)),
            ),
        ),
        (
            "option",
            e.seq(
                _port(e, "p_present", "present"),
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                _info(e, "option_of", tm_ref(e, "option", e.v("elem_ref")), "oi"),
                e.let("osome", e.call_m0(e.v("oi"), "some")),
                e.let("onone", e.call_m0(e.v("oi"), "none")),
                *[
                    stmt
                    for wrap, guard in [
                        (
                            lambda x: _boxed(e, e.v("elem_rnet"), x),
                            lambda st: e.if_only(_box_has(e, e.v("elem_rnet")), st),
                        ),
                        (lambda x: x, lambda st: st),
                    ]
                    for stmt in [
                        guard(
                            S_(
                                e.let(
                                    "__ov",
                                    e.if_else(
                                        _V(e, "p_present", False),
                                        _valued(
                                            e,
                                            "__os",
                                            e.let("__x", _run(e, "elem", False)),
                                            e.call(lo(e, "osome"), wrap(e.v("__x"))),
                                        ),
                                        e.call(lo(e, "onone"), e.tup()),
                                    ),
                                ),
                                _A(e, "p_out", e.v("__ov"), False),
                            )
                        )
                    ]
                ],
            ),
        ),
        ("sized", _sized_read(e)),
        (
            "captured",
            e.seq(
                _port(e, "p_bytes", "bytes"),
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                S_(
                    e.let("__c0", e.v("__pos")),
                    e.let("__x", _run(e, "elem", False)),
                    *copy_bytes(
                        e,
                        "__cb",
                        e.mb.operator_add(e.v("__data"), e.v("__c0")),
                        e.mb.operator_sub(e.v("__pos"), e.v("__c0")),
                    ),
                    _A(e, "p_bytes", e.v("__cb"), False),
                    _A(e, "p_out", e.v("__x"), False),
                ),
            ),
        ),
        ("at", _at_read(e, k)),
        ("scan_back", _scan_read(e, k)),
        (
            "call",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_read", e.call_m(e.v("codec"), "pread", e.fld(k, "procedure"))),
                S_(
                    e.let("__res", _fn_call(e, "fn_read", "call_read")),
                    e.mb.set(e.v("__pos"), e.fld(e.v("__res"), "pos")),
                    e.let("__v", e.fld(e.v("__res"), "value")),
                    _A(e, "p_out", e.v("__v"), False),
                ),
            ),
        ),
        (
            "serial_custom",
            e.seq(
                _port(e, "p_out", "output"),
                *_fn_lets(e, "fn_read", e.fld(k, "read"), "serial_read"),
                S_(
                    e.let("__res", _fn_call(e, "fn_read", "serial_read")),
                    e.let("__n", _checked_count(e, e.fld(e.v("__res"), "len"), False)),
                    _eof_check(e, e.v("__n")),
                    _bump(e, e.v("__n")),
                    e.let("__v", e.fld(e.v("__res"), "value")),
                    _A(e, "p_out", e.v("__v"), False),
                ),
            ),
        ),
        (
            "custom",
            e.seq(
                _port(e, "p_out", "output"),
                *_fn_lets(e, "fn_read", e.fld(k, "read"), "custom_read"),
                S_(e.let("__v", _fn_call(e, "fn_read", "custom_read")), _A(e, "p_out", e.v("__v"), False)),
            ),
        ),
        (
            "derive",
            e.seq(
                _port(e, "p_out", "output"),
                *_fn_lets(e, "fn_code", e.fld(k, "code"), "derive"),
                S_(e.let("__v", _fn_call(e, "fn_code", "derive")), _A(e, "p_out", e.v("__v"), False)),
            ),
        ),
        ("check", e.seq(*_fn_lets(e, "fn_code", e.fld(k, "code"), "check"), S_(_fn_call(e, "fn_code", "check")))),
        (
            "computed",
            e.seq(
                *_fn_lets(e, "fn_check", e.fld(k, "check"), "computed_check"),
                S_(_fn_call(e, "fn_check", "computed_check")),
            ),
        ),
        (
            "assert_eq",
            e.seq(
                _port(e, "p_a", "a"),
                _port(e, "p_b", "b"),
                e.let("netk", key(e, e.fld(ib_call(e, "net_of", e.v("p_a")), "uid"))),
                S_(
                    e.if_only(
                        e.not_(G(e, "gen_eq", lo(e, "codec"), lo(e, "netk"), _V(e, "p_a", False), _V(e, "p_b", False))),
                        throw(e, "mismatch", (), e.v("__pos")),
                    )
                ),
            ),
        ),
        (
            "const_",
            e.seq(
                _port(e, "p_in", "input"),
                by_constv(
                    e,
                    e.fld(k, "value"),
                    lambda kind: e.seq(
                        *_lits(e, kind, e.int_of(-1)),
                        S_(
                            e.if_only(
                                e.not_(_const_cond(e, kind, _V(e, "p_in", False))), throw(e, "magic", (), e.v("__pos"))
                            )
                        ),
                    ),
                ),
            ),
        ),
        ("object", _object_read(e, k)),
        ("int", _int(e, k, False)),
        (
            "bool_",
            e.seq(
                _port(e, "p_in", "int"),
                _port(e, "p_out", "output"),
                S_(
                    e.let("__v", e.not_(e.eq(wrap(e, _V(e, "p_in", False), M(e, "t_u64")), e.n(0)))),
                    _A(e, "p_out", e.v("__v"), False),
                ),
            ),
        ),
        ("float_", _float(e, k, False)),
        (
            "string_utf8",
            e.seq(
                _port(e, "p_in", "bytes"),
                _port(e, "p_out", "output"),
                S_(
                    e.let("__bi", _V(e, "p_in", False)),
                    e.if_only(
                        e.not_(
                            RT(
                                e,
                                "iby_utf8_ok",
                                e.mb.field(e.v("__bi"), M(e, "vec_data_key")),
                                e.fld(e.v("__bi"), "len"),
                            )
                        ),
                        throw(e, "utf8", (), e.v("__pos")),
                    ),
                    *copy_bytes(e, "__s", e.mb.field(e.v("__bi"), M(e, "vec_data_key")), e.fld(e.v("__bi"), "len")),
                    _A(e, "p_out", e.v("__s"), False),
                ),
            ),
        ),
    ]


def _pad(e, rel):
    """Snippet: the padding (a usize) to the alignment (`al`, `sh` host lets) after `rel` (a usize) bytes from the
    scope's start."""
    al = usize(e, lo(e, "al"))
    return e.mb.operator_mod(
        e.mb.operator_sub(al, e.mb.operator_mod(e.mb.operator_add(rel, usize(e, lo(e, "sh"))), al)), al
    )


def _varint_read(e, k):
    u = e.v("__u")
    return e.seq(
        _port(e, "p_out", "output"),
        *_type_lets(e, "p_out", "ot"),
        e.let("zig", e.fld(k, "zigzag")),
        ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__vk", RT(e, "iby_varint_size", _here(e), e.mb.operator_sub(e.v("__end"), e.v("__pos")))),
                    e.if_only(e.eq(e.v("__vk"), e.n(0)), throw(e, "eof", [("needed", usize(e, e.n(1)))], e.v("__pos"))),
                    e.if_only(
                        e.not_(RT(e, "iby_varint_fits", _here(e), e.v("__vk"))), throw(e, "varint", (), e.v("__pos"))
                    ),
                    e.let("__u", RT(e, "iby_varint_get", _here(e), e.v("__vk"))),
                    _bump(e, e.v("__vk")),
                    e.let(
                        "__v",
                        e.if_else(
                            e.mb.as_(lo(e, "zig"), M(e, "t_i1")),
                            wrap(
                                e,
                                e.mb.operator_xor(
                                    wrap(e, e.mb.operator_ushr(u, e.n(1)), M(e, "t_i64")),
                                    e.mb.operator_neg(wrap(e, e.mb.operator_and(u, e.n(1)), M(e, "t_i64"))),
                                ),
                                lo(e, "ot"),
                            ),
                            wrap(e, u, lo(e, "ot")),
                        ),
                    ),
                    _A(e, "p_out", e.v("__v"), False),
                ),
            ),
        ),
    )


def _array_read(e, k):
    """An array: elements read into a vec: `len` of them (dynamic), `count` (fixed), to the region's end
    (remaining), or until an element's `stop` is true (that element included)."""

    def wrap_elem(x):
        return _boxed(e, e.v("elem_rnet"), x)

    def code(cond, pre, wrap):
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    *pre(),
                    e.let("__ar", e.call(lo(e, "lnew"), e.tup())),
                    e.let("__ai", usize(e, e.n(0))),
                    _loop(
                        e,
                        "__al",
                        cond(),
                        e.let("__ae", _run(e, "elem", False)),
                        e.call(e.fld(e.v("__ar"), "push"), wrap(e.v("__ae"))),
                        e.mb.set(e.v("__ai"), e.mb.operator_add(e.v("__ai"), e.n(1))),
                    ),
                    _A(e, "p_out", e.v("__ar"), False),
                ),
            ),
        )

    def coded(cond, pre=lambda: []):
        """Host: the elements boxed when the element scope's root net is held as a box (each snippet made once)."""
        return e.seq(
            e.if_only(_box_has(e, e.v("elem_rnet")), code(cond, pre, wrap_elem)),
            code(cond, pre, lambda x: x),
        )

    stop = e.mb.scope_use_key(lo(e, "stk2"))

    def until(wrap):
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__ar", e.call(lo(e, "lnew"), e.tup())),
                    _loop(
                        e,
                        "__al",
                        _true(e),
                        e.mb.bind_key(lo(e, "stk2"), _false(e)),
                        e.let("__ae", G(e, "gen_scope_stop", lo(e, "codec"), lo_key(e, "elem"), lo_key(e, "p_stop"))),
                        e.call(e.fld(e.v("__ar"), "push"), wrap(e.v("__ae"))),
                        e.if_only(stop, e.mb.return_label("__al")),
                    ),
                    _A(e, "p_out", e.v("__ar"), False),
                ),
            ),
        )

    return e.seq(
        _port(e, "p_out", "output"),
        *_elem_lets(e, _first_elem(e)),
        _info(e, "list_of", tm_ref(e, "list", e.v("elem_ref")), "li"),
        e.let("lnew", e.call_m0(e.v("li"), "new")),
        e.let("mode", e.fld(k, "mode")),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(0)),
            e.seq(
                _port(e, "p_len", "len"),
                *_count_lets(e, "__cn", _V(e, "p_len", False), "p_len"),
                coded(
                    lambda: e.mb.operator_lt(e.v("__ai"), e.v("__an")),
                    lambda: [_count(e, "__an", "__cn")],
                ),
            ),
        ),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(1)),
            e.seq(
                e.let("count", e.fld(k, "count")),
                coded(lambda: e.mb.operator_lt(e.v("__ai"), usize(e, lo(e, "count")))),
            ),
        ),
        e.if_only(e.eq(e.v("mode"), e.int_of(2)), coded(lambda: e.mb.operator_lt(e.v("__pos"), e.v("__end")))),
        e.let(
            "p_stop", ib_call(e, "port_named", e.call_m(e.fld(e.v("elem"), "nodes"), "get", e.int_of(0)), e.s("stop"))
        ),
        e.let("stk2", stop_key(e, e.fld(e.v("p_stop"), "uid"))),
        e.if_only(_box_has(e, e.v("elem_rnet")), until(wrap_elem)),
        until(lambda x: x),
    )


def _enum_read(e):
    """An enum: the variants' tags tested in order, the first matching variant's scope read as the payload (a
    variant carrying nothing has none); for any other tag the default's (its tag node reading the tag from a
    binding the enum makes), or a `tag` error."""
    tag = _V(e, "p_tag", False)

    # Each link of the chain yields the union value (assigned once after it): the links are staged apart and grafted
    # into each other's branches, which leaves the branches' bindings alone only if nothing is stored in them.
    def wrap_vs(x):
        return _boxed(e, e.v("vs_rnet"), x)

    def arm(with_elem, wrap=lambda x: x):
        if not with_elem:
            return _make(e, e.tup())
        return _valued(e, "__ea", e.let("__pl", _run(e, "vs", False)), _make(e, wrap(e.v("__pl"))))

    def default_arm(copy, wrap):
        bind = (
            [
                e.let("__tb", tag),
                *copy_bytes(e, "__tg", e.mb.field(e.v("__tb"), M(e, "vec_data_key")), e.fld(e.v("__tb"), "len")),
            ]
            if copy
            else [e.let("__tg", tag)]
        )
        return _valued(
            e,
            "__ea",
            *bind,
            e.mb.bind_key(lo(e, "tgk"), e.v("__tg")),
            e.let("__pl", _run(e, "vs", False)),
            _make(e, wrap(e.v("__pl"))),
        )

    def by_box(boxed, plain):
        """Host: `boxed` when the variant's scope root net is held as a box, else `plain`."""
        return e.if_else(_box_has(e, e.v("vs_rnet")), boxed, plain)

    return e.seq(
        _port(e, "p_tag", "tag"),
        _port(e, "p_out", "output"),
        e.let("rest", e.list_new(e.mb.types_cve())),
        e.if_else(
            e.mb.operator_gt(e.fld(e.fld(e.v("node"), "default"), "len"), e.int_of(0)),
            e.seq(
                e.let("d", e.call_m(e.fld(e.v("node"), "default"), "get", e.int_of(0))),
                *_elem_lets(e, e.fld(e.v("d"), "element"), "vs"),
                e.let("vh", e.fld(e.v("d"), "variant")),
                e.let("tgk", tag_key(e, e.fld(e.fld(e.v("d"), "dummy"), "uid"))),
                e.if_else(
                    is_byte_vec(e, ib_call(e, "net_of", e.v("p_tag"))),
                    by_box(
                        e.push(e.v("rest"), S(e, default_arm(True, wrap_vs))),
                        e.push(e.v("rest"), S(e, default_arm(True, lambda x: x))),
                    ),
                    by_box(
                        e.push(e.v("rest"), S(e, default_arm(False, wrap_vs))),
                        e.push(e.v("rest"), S(e, default_arm(False, lambda x: x))),
                    ),
                ),
            ),
            e.push(e.v("rest"), S(e, throw(e, "tag", (), e.v("__pos")))),
        ),
        # the variants checked in order: the chain is built from the last
        e.let("vars", e.fld(e.v("node"), "variants")),
        e.let("vi", e.mb.operator_sub(e.fld(e.v("vars"), "len"), e.int_of(1))),
        _host_loop(
            e,
            "__vl",
            e.mb.operator_ge(e.v("vi"), e.int_of(0)),
            e.let("vr", e.call_m(e.v("vars"), "get", e.v("vi"))),
            e.let("vh", e.fld(e.v("vr"), "variant")),
            e.let("condl", e.list_new(e.mb.types_cve())),
            by_constv(
                e,
                e.fld(e.v("vr"), "tag"),
                lambda kind: e.seq(*_lits(e, kind, e.v("vi")), e.push(e.v("condl"), S(e, _const_cond(e, kind, tag)))),
            ),
            e.let("cond", e.call_m(e.v("condl"), "get", e.int_of(0))),
            e.let("tail", e.call_m(e.v("rest"), "get", e.int_of(0))),
            e.if_else(
                e.eq(e.fld(e.fld(e.v("vr"), "element"), "len"), e.int_of(0)),
                e.call_m(
                    e.v("rest"),
                    "set",
                    e.tup(e.int_of(0), S(e, e.if_else(graft(e, e.v("cond")), arm(False), graft(e, e.v("tail"))))),
                ),
                e.seq(
                    *_elem_lets(e, e.call_m(e.fld(e.v("vr"), "element"), "get", e.int_of(0)), "vs"),
                    by_box(
                        e.call_m(
                            e.v("rest"),
                            "set",
                            e.tup(
                                e.int_of(0),
                                S(e, e.if_else(graft(e, e.v("cond")), arm(True, wrap_vs), graft(e, e.v("tail")))),
                            ),
                        ),
                        e.call_m(
                            e.v("rest"),
                            "set",
                            e.tup(
                                e.int_of(0), S(e, e.if_else(graft(e, e.v("cond")), arm(True), graft(e, e.v("tail"))))
                            ),
                        ),
                    ),
                ),
            ),
            e.mb.set(e.v("vi"), e.mb.operator_sub(e.v("vi"), e.int_of(1))),
        ),
        e.let("chain", e.call_m(e.v("rest"), "get", e.int_of(0))),
        ret_code(e, S(e, e.seq(e.let("__u", graft(e, e.v("chain"))), _A(e, "p_out", e.v("__u"), False)))),
    )


def _region(e, n_expr, seeks):
    """Snippet lets entering an isolated region of `n_expr` bytes at `__pos` (its stream root's region; `seeks`:
    it seeks from its end, so it tracks how far before its end a positioned region reached)."""
    return [
        e.let("__end", e.mb.operator_add(e.v("__pos"), n_expr)),
        e.let("__rbase", e.v("__pos")),
        *([e.let("__tail", usize(e, e.n(0)))] if seeks else []),
    ]


def _sized_read(e):
    """A sized region: the element read from exactly `len` bytes (an isolated region: its own stream root), an
    `unconsumed` error unless it consumed all of them (a positioned region read from the end counts)."""

    def code(seeks):
        consumed = e.mb.operator_sub(e.v("__pos"), e.v("__s0"))
        if seeks:
            consumed = e.mb.operator_add(consumed, e.v("__tail"))
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    _count(e, "__n", "__cn"),
                    _eof_check(e, e.v("__n")),
                    e.let("__s0", e.v("__pos")),
                    e.let(
                        "__sz",
                        _valued(
                            e,
                            "__szb",
                            *_region(e, e.v("__n"), seeks),
                            e.let("__x", _run(e, "elem", False)),
                            e.let("__c", consumed),
                            e.if_only(
                                e.not_(e.eq(e.v("__c"), e.v("__n"))),
                                throw(e, "unconsumed", [("consumed", e.v("__c")), ("len", e.v("__n"))], e.v("__s0")),
                            ),
                            taken(e, e.v("__x"), "elem_t"),
                        ),
                    ),
                    e.mb.set(e.v("__pos"), e.mb.operator_add(e.v("__s0"), e.v("__n"))),
                    _A(e, "p_out", e.v("__sz"), False),
                ),
            ),
        )

    return e.seq(
        _port(e, "p_len", "len"),
        _port(e, "p_out", "output"),
        *_elem_lets(e, _first_elem(e)),
        *_count_lets(e, "__cn", _V(e, "p_len", False), "p_len"),
        e.if_else(ib_call(e, "seeks_from_end", e.v("elem")), code(True), code(False)),
    )


def _at_read(e, k):
    """A positioned region: the element read at `pos` from the stream root's region's start (an `eof` error past its
    end) or before its end (a `before_start` error past its start), the position restored after."""

    def code(end, iso):
        stmts = [_count(e, "__p0", "__cn")]
        if end:
            if iso:
                stmts.append(
                    e.if_only(e.mb.operator_gt(e.v("__p0"), e.v("__tail")), e.mb.set(e.v("__tail"), e.v("__p0")))
                )
            stmts += [
                e.if_only(
                    e.mb.operator_gt(e.v("__p0"), e.mb.operator_sub(e.v("__end"), e.v("__rbase"))),
                    throw(e, "before_start", [("distance", e.v("__p0"))], e.v("__pos")),
                ),
                e.let("__p", e.mb.operator_sub(e.mb.operator_sub(e.v("__end"), e.v("__rbase")), e.v("__p0"))),
            ]
        else:
            stmts += [
                e.let("__p", e.v("__p0")),
                e.if_only(
                    e.mb.operator_gt(e.v("__p"), e.mb.operator_sub(e.v("__end"), e.v("__rbase"))),
                    throw(e, "eof", [("needed", e.v("__p"))], e.v("__pos")),
                ),
            ]
        stmts += [
            e.let("__saved", e.v("__pos")),
            e.mb.set(e.v("__pos"), e.mb.operator_add(e.v("__rbase"), e.v("__p"))),
            e.let("__x", _run(e, "elem", False)),
            e.mb.set(e.v("__pos"), e.v("__saved")),
            _A(e, "p_out", e.v("__x"), False),
        ]
        return ret_code(e, S(e, e.seq(*stmts)))

    return e.seq(
        _port(e, "p_pos", "pos"),
        _port(e, "p_out", "output"),
        *_elem_lets(e, _first_elem(e)),
        *_count_lets(e, "__cn", _V(e, "p_pos", False), "p_pos"),
        e.let("iso", ib_call(e, "is_isolated", ib_call(e, "stream_root", e.v("scope")))),
        e.if_else(
            e.fld(k, "end"),
            e.if_else(e.v("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _scan_read(e, k):
    """A scanned region: the signature searched backwards in the last `max_distance` bytes of the stream root's
    region, the element read from after each match (an isolated region to the end; a candidate that fails to parse
    or leaves bytes after it is passed over) until one reads, else a `not_found` error."""
    siglen = lit_len(e)

    def code(iso, seeks):
        stmts = [
            e.let("__len", e.mb.operator_sub(e.v("__end"), e.v("__rbase"))),
            e.let(
                "__wst",
                e.if_else(
                    e.mb.operator_gt(e.v("__len"), usize(e, lo(e, "maxd"))),
                    e.mb.operator_sub(e.v("__end"), usize(e, lo(e, "maxd"))),
                    e.v("__rbase"),
                ),
            ),
            e.let("__wn", e.mb.operator_sub(e.v("__end"), e.v("__wst"))),
            # whether a match read (`__hit`) and its index in the window (`__found`, read only once one did)
            e.let("__hit", _false(e)),
            e.let("__found", usize(e, e.n(0))),
            e.let("__next", e.v("__wn")),
            e.let("__val", e.call(lo(e, "onone"), e.tup())),
            _loop(
                e,
                "__scan",
                e.not_(e.v("__hit")),
                e.let(
                    "__i",
                    e.match_of(
                        RT(
                            e,
                            "iby_find_back",
                            e.mb.operator_add(e.v("__data"), e.v("__wst")),
                            e.v("__wn"),
                            lit_ptr(e),
                            siglen,
                            e.v("__next"),
                        ),
                        "__fi",
                        None,
                        p("some", e.v("__fi")),
                        p("none", e.mb.return_label("__scan")),
                    ),
                ),
                e.mb.set(e.v("__next"), e.v("__i")),
                e.let("__at", e.mb.operator_add(e.mb.operator_add(e.v("__wst"), e.v("__i")), siglen)),
                e.mb.try_catch_finally(
                    e.seq(
                        e.let("__pos", e.v("__at")),
                        *_region(e, e.mb.operator_sub(e.v("__end"), e.v("__at")), seeks),
                        e.let("__x", _run(e, "elem", False)),
                        e.if_only(
                            e.not_(e.eq(e.v("__pos"), e.v("__end"))),
                            throw(
                                e,
                                "unconsumed",
                                [
                                    ("consumed", e.mb.operator_sub(e.v("__pos"), e.v("__at"))),
                                    ("len", e.mb.operator_sub(e.v("__end"), e.v("__at"))),
                                ],
                                e.v("__at"),
                            ),
                        ),
                        e.mb.set(e.v("__val"), e.call(lo(e, "osome"), e.v("__x"))),
                        e.mb.set(e.v("__found"), e.v("__i")),
                        e.mb.set(e.v("__hit"), _true(e)),
                    ),
                    ("__e", M(e, "err_t"), e.seq()),
                    None,
                ),
            ),
            e.if_only(e.not_(e.v("__hit")), throw(e, "not_found", (), e.v("__pos"))),
        ]
        if iso:
            tail = e.mb.operator_sub(e.v("__wn"), e.v("__found"))
            stmts.append(e.if_only(e.mb.operator_gt(tail, e.v("__tail")), e.mb.set(e.v("__tail"), tail)))
        stmts += [
            e.let(
                "__y",
                e.match_of(e.v("__val"), "__yv", None, p("some", taken(e, e.v("__yv"), "elem_t")), p("none", trap(e))),
            ),
            _A(e, "p_out", e.v("__y"), False),
        ]
        return ret_code(e, S(e, e.seq(*stmts)))

    return e.seq(
        _port(e, "p_out", "output"),
        *_elem_lets(e, _first_elem(e)),
        _info(e, "option_of", tm_ref(e, "option", e.v("elem_ref")), "oi"),
        e.let("osome", e.call_m0(e.v("oi"), "some")),
        e.let("onone", e.call_m0(e.v("oi"), "none")),
        *lit_lets(e, e.int_of(-1)),
        e.let("maxd", e.call_m(e.fld(k, "max_distance"), "wrap", e.mb.types_int())),
        e.let("iso", ib_call(e, "is_isolated", ib_call(e, "stream_root", e.v("scope")))),
        e.let("seeks", ib_call(e, "seeks_from_end", e.v("elem"))),
        e.if_else(
            e.v("iso"),
            e.if_else(e.v("seeks"), code(True, True), code(True, False)),
            e.if_else(e.v("seeks"), code(False, True), code(False, False)),
        ),
    )


def _object_read(e, k):
    """An object: its fields' values taken into the struct (one without fields is its type's zero: values.zero)."""
    fnet = ib_call(e, "net_of", e.v("fp"))
    return object_read(
        e,
        e.v("gr"),
        e.fld(k, "type"),
        lambda: e.if_else(_box_has(e, fnet), S(e, _boxed(e, fnet, _TK(e, "fp"))), S(e, _TK(e, "fp"))),
        lambda v: _A(e, "p_out", v, False),
        lambda: S(
            e,
            e.call(up(e, e.fld(e.v("values"), "zero")), e.lower(e.call_m(e.v("gr"), "type", e.fld(k, "type")))),
        ),
    )


def _int(e, k, write):
    """An int: reading, its value from its input (whole bytes assembled by endianness, or a bit field), sign-extended
    when signed, at the output's width; writing, its input from its value (whole bytes: the value must fit them; a
    bit field: the assignment checks its width)."""
    signed = e.mb.as_(lo(e, "signed"), M(e, "t_i1"))

    def width(bytes_):
        return i32(e, e.mb.operator_mul(lo(e, "n"), e.n(8))) if bytes_ else i32(e, lo(e, "n"))

    def read_code(bytes_):
        if bytes_:
            raw = [
                e.let("__iv", _V(e, "p_in", False)),
                e.let(
                    "__u",
                    RT(
                        e,
                        "iby_get_uint",
                        e.mb.field(e.v("__iv"), M(e, "vec_data_key")),
                        usize(e, lo(e, "n")),
                        e.mb.as_(lo(e, "big"), M(e, "t_i1")),
                    ),
                ),
            ]
        else:
            raw = [e.let("__u", wrap(e, _V(e, "p_in", False), M(e, "t_u64")))]
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    *raw,
                    e.let(
                        "__v",
                        e.if_else(
                            signed,
                            wrap(e, RT(e, "iby_sign_extend", e.v("__u"), width(bytes_)), lo(e, "ot")),
                            wrap(e, e.v("__u"), lo(e, "ot")),
                        ),
                    ),
                    _A(e, "p_out", e.v("__v"), False),
                ),
            ),
        )

    def write_code(bytes_):
        v64 = wrap(e, e.v("__v"), M(e, "t_i64"))
        stmts = [
            e.let("__v", _V(e, "p_out", True)),
            e.if_only(
                e.not_(RT(e, "iby_fits", v64, width(bytes_), signed)),
                throw(e, "range", [("value", v64), ("bits", width(bytes_))]),
            ),
        ]
        if bytes_:
            stmts += [
                e.let("__b", bytes_new(e)),
                e.call(e.fld(e.v("__b"), "zeroed"), usize(e, lo(e, "n"))),
                RT(
                    e,
                    "iby_put_uint",
                    e.mb.field(e.v("__b"), M(e, "vec_data_key")),
                    usize(e, lo(e, "n")),
                    e.mb.as_(lo(e, "big"), M(e, "t_i1")),
                    wrap(e, e.v("__v"), M(e, "t_u64")),
                ),
                _A(e, "p_in", e.v("__b"), True),
            ]
        else:
            stmts += [
                e.let("__iv", wrap(e, wrap(e, e.v("__v"), M(e, "t_u64")), lo(e, "it"))),
                _A(e, "p_in", e.v("__iv"), True),
            ]
        return ret_code(e, S(e, e.seq(*stmts)))

    code = write_code if write else read_code
    return e.seq(
        _port(e, "p_in", "input"),
        _port(e, "p_out", "output"),
        *_type_lets(e, "p_out", "ot"),
        *_type_lets(e, "p_in", "it"),
        e.let("big", e.fld(k, "big")),
        e.let("signed", e.fld(k, "signed")),
        e.match_of(
            e.call_m(e.fld(ib_call(e, "net_of", e.v("p_in")), "type"), "get", e.int_of(0)),
            "__it",
            e.mb.panic(e.s("inarybay-llvm: an int's input must be bytes or bits")),
            p("bytes", e.seq(e.let("n", e.fld(e.v("__it"), "n")), code(True))),
            p("bits", e.seq(e.let("n", e.fld(e.v("__it"), "n")), code(False))),
        ),
    )


def _float(e, k, write):
    """A float: the IEEE 754 bits of its 4 or 8 bytes by endianness."""

    def code(size):
        get, put = ("iby_get_f64", "iby_put_f64") if size == 8 else ("iby_get_f32", "iby_put_f32")
        big = e.mb.as_(lo(e, "big"), M(e, "t_i1"))
        if not write:
            stmts = [
                e.let("__iv", _V(e, "p_in", False)),
                e.let("__v", RT(e, get, e.mb.field(e.v("__iv"), M(e, "vec_data_key")), big)),
                _A(e, "p_out", e.v("__v"), False),
            ]
        else:
            stmts = [
                e.let("__fv", _V(e, "p_out", True)),
                e.let("__b", bytes_new(e)),
                e.call(e.fld(e.v("__b"), "zeroed"), usize(e, e.n(size))),
                RT(e, put, e.mb.field(e.v("__b"), M(e, "vec_data_key")), big, e.v("__fv")),
                _A(e, "p_in", e.v("__b"), True),
            ]
        return ret_code(e, S(e, e.seq(*stmts)))

    return e.seq(
        _port(e, "p_in", "bytes"),
        _port(e, "p_out", "output"),
        e.let("big", e.fld(k, "big")),
        e.match_of(
            e.call_m(e.fld(ib_call(e, "net_of", e.v("p_in")), "type"), "get", e.int_of(0)),
            "__ft",
            e.mb.panic(e.s("inarybay-llvm: a float's input must be 4 or 8 bytes")),
            p("bytes", e.if_else(e.eq(e.fld(e.v("__ft"), "n"), e.int_of(4)), code(4), code(8))),
        ),
    )


# --- writing: the value phase ---


def _write_arms(e):
    k = e.v("__k")
    S_ = lambda *stmts: ret_code(e, S(e, e.seq(*stmts)))  # noqa: E731
    new_w = e.let("__w2", bytes_new(e))
    return [
        (
            "dynamic_bytes",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                *_len_lets(e, "p_len"),
                with_len(e, [], _checked_len(e, e.fld(_V(e, "p_out", True), "len"))),
            ),
        ),
        (
            "varint",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("zig", e.fld(k, "zigzag")),
                S_(
                    e.let("__x", wrap(e, _V(e, "p_out", True), M(e, "t_i64"))),
                    e.let(
                        "__u",
                        e.if_else(
                            e.mb.as_(lo(e, "zig"), M(e, "t_i1")),
                            wrap(
                                e,
                                e.mb.operator_xor(
                                    e.mb.operator_shl(e.v("__x"), e.n(1)), e.mb.operator_shr(e.v("__x"), e.n(63))
                                ),
                                M(e, "t_u64"),
                            ),
                            wrap(e, e.v("__x"), M(e, "t_u64")),
                        ),
                    ),
                    e.let("__vb", bytes_new(e)),
                    e.call(e.fld(e.v("__vb"), "zeroed"), RT(e, "iby_varint_len", e.v("__u"))),
                    RT(e, "iby_varint_put", e.mb.field(e.v("__vb"), M(e, "vec_data_key")), e.v("__u")),
                    _seg_set(e, e.v("__vb")),
                ),
            ),
        ),
        ("array", _array_write(e, k)),
        ("enum_", _enum_write(e)),
        (
            "option",
            e.seq(
                _port(e, "p_present", "present"),
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                # matched in place (the option is left as it is), the payload bound by the root's name (through its
                # box when the element scope's root net is held as one)
                e.if_only(
                    _box_has(e, e.v("elem_rnet")),
                    S_(
                        e.mb.match_of(
                            _V(e, "p_out", True),
                            e.mb.str("__ob0"),
                            [
                                (
                                    e.mb.str("some"),
                                    e.seq(
                                        e.mb.bind_key(lo(e, "elem_rk"), _unboxed(e, e.v("elem_rnet"), e.v("__ob0"))),
                                        e.let("__ob", _run(e, "elem", True)),
                                        _seg_set(e, e.v("__ob")),
                                        e.let("__pr", _true(e)),
                                        _A(e, "p_present", e.v("__pr"), True),
                                    ),
                                ),
                                (
                                    e.mb.str("none"),
                                    e.seq(e.let("__pr", _false(e)), _A(e, "p_present", e.v("__pr"), True)),
                                ),
                            ],
                            None,
                        )
                    ),
                ),
                S_(
                    e.mb.match_of(
                        _V(e, "p_out", True),
                        lo(e, "elem_rk"),
                        [
                            (
                                e.mb.str("some"),
                                e.seq(
                                    e.let("__ob", _run(e, "elem", True)),
                                    _seg_set(e, e.v("__ob")),
                                    e.let("__pr", _true(e)),
                                    _A(e, "p_present", e.v("__pr"), True),
                                ),
                            ),
                            (
                                e.mb.str("none"),
                                e.seq(e.let("__pr", _false(e)), _A(e, "p_present", e.v("__pr"), True)),
                            ),
                        ],
                        None,
                    )
                ),
            ),
        ),
        (
            "sized",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                _root_port(e, "elem", "p_out"),
                *_len_lets(e, "p_len"),
                with_len(
                    e,
                    [
                        e.let("__sb", _run(e, "elem", True)),
                        e.let("__sn", e.fld(e.v("__sb"), "len")),
                        _seg_set(e, e.v("__sb")),
                    ],
                    _checked_len(e, e.v("__sn")),
                ),
            ),
        ),
        (
            "captured",
            e.seq(
                _port(e, "p_bytes", "bytes"),
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                _root_port(e, "elem", "p_out"),
                S_(
                    e.let("__cb", _run(e, "elem", True)),
                    *copy_bytes(e, "__cc", e.mb.field(e.v("__cb"), M(e, "vec_data_key")), e.fld(e.v("__cb"), "len")),
                    _seg_set(e, e.v("__cb")),
                    _A(e, "p_bytes", e.v("__cc"), True),
                ),
            ),
        ),
        (
            "at",
            e.seq(
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                _root_port(e, "elem", "p_out"),
                S_(
                    e.let("__ab", _run(e, "elem", True)),
                    _seg_set(e, e.v("__ab")),
                ),
            ),
        ),
        (
            "scan_back",
            e.seq(
                _port(e, "p_out", "output"),
                *_elem_lets(e, _first_elem(e)),
                *lit_lets(e, e.int_of(-1)),
                _root_port(e, "elem", "p_out"),
                S_(
                    e.let("__eb", _run(e, "elem", True)),
                    *_append(e, field(e, state(e), "ssk"), lit_ptr(e), lit_len(e)),
                    _seg_set(e, e.v("__eb")),
                ),
            ),
        ),
        (
            "call",
            e.seq(
                e.let("fn_write", e.call_m(e.v("codec"), "pwrite", e.fld(k, "procedure"))),
                S_(e.let("__w2", _fn_call(e, "fn_write", "call_write")), _seg_set(e, e.v("__w2"))),
            ),
        ),
        (
            "serial_custom",
            e.seq(
                *_fn_lets(e, "fn_write", e.fld(k, "write"), "serial_write"),
                e.if_else(
                    e.eq(e.fld(ib_call(e, "inputs_of", e.v("node")), "len"), e.int_of(0)),
                    S_(new_w, _fn_call(e, "fn_write", "serial_write"), _seg_set(e, e.v("__w2"))),
                    S_(
                        new_w,
                        e.let("__res", _fn_call(e, "fn_write", "serial_write")),
                        _results(e, e.v("__res")),
                        _seg_set(e, e.v("__w2")),
                    ),
                ),
            ),
        ),
        (
            "custom",
            e.seq(
                *_fn_lets(e, "fn_write", e.fld(k, "write"), "custom_write"),
                e.if_else(
                    e.eq(e.fld(ib_call(e, "inputs_of", e.v("node")), "len"), e.int_of(0)),
                    S_(_fn_call(e, "fn_write", "custom_write")),
                    S_(e.let("__res", _fn_call(e, "fn_write", "custom_write")), _results(e, e.v("__res"))),
                ),
            ),
        ),
        (
            "derive",
            e.seq(
                _port(e, "p_out", "output"),
                *_fn_lets(e, "fn_code", e.fld(k, "code"), "derive_write"),
                S_(e.let("__v", _fn_call(e, "fn_code", "derive_write")), _A(e, "p_out", e.v("__v"), True)),
            ),
        ),
        (
            "computed",
            e.seq(
                *_fn_lets(e, "fn_compute", e.fld(k, "compute"), "computed_compute"),
                e.if_else(
                    e.eq(e.fld(ib_call(e, "inputs_of", e.v("node")), "len"), e.int_of(0)),
                    S_(_fn_call(e, "fn_compute", "computed_compute")),
                    S_(e.let("__res", _fn_call(e, "fn_compute", "computed_compute")), _results(e, e.v("__res"))),
                ),
            ),
        ),
        (
            "const_",
            e.seq(
                _port(e, "p_in", "input"),
                *_type_lets(e, "p_in", "cty"),
                by_constv(
                    e,
                    e.fld(k, "value"),
                    lambda kind: e.seq(
                        *_lits(e, kind, e.int_of(-1)),
                        S_(e.let("__cv", _const_value(e, kind, "cty")), _A(e, "p_in", e.v("__cv"), True)),
                    ),
                ),
            ),
        ),
        ("object", _object_write(e)),
        ("int", _int(e, k, True)),
        (
            "bool_",
            e.seq(
                _port(e, "p_in", "int"),
                _port(e, "p_out", "output"),
                *_type_lets(e, "p_in", "it"),
                S_(
                    e.let(
                        "__iv",
                        e.if_else(_V(e, "p_out", True), e.mb.as_(e.n(1), lo(e, "it")), e.mb.as_(e.n(0), lo(e, "it"))),
                    ),
                    _A(e, "p_in", e.v("__iv"), True),
                ),
            ),
        ),
        ("float_", _float(e, k, True)),
        (
            "string_utf8",
            e.seq(
                _port(e, "p_in", "bytes"),
                _port(e, "p_out", "output"),
                S_(
                    *copy_bytes(
                        e,
                        "__sb",
                        e.mb.field(_V(e, "p_out", True), M(e, "vec_data_key")),
                        e.fld(_V(e, "p_out", True), "len"),
                    ),
                    _A(e, "p_in", e.v("__sb"), True),
                ),
            ),
        ),
    ]


def _array_write(e, k):
    """An array: each element's scope written in order into the array's segment (the element's root is the element
    of the array's value in place: `relem`, the index bound by a name unique to the node); the element count is the
    length (dynamic), must be the count (fixed)."""
    ai = e.mb.scope_use_key(lo(e, "aik"))

    def loop():
        """Snippet statements (made once per snippet) writing the elements into `__ab`, `__an` the element count."""
        return [
            e.let("__ab", bytes_new(e)),
            e.let("__an", e.fld(_V(e, "p_out", True), "len")),
            e.mb.bind_key(lo(e, "aik"), usize(e, e.n(0))),
            _loop(
                e,
                "__al",
                e.mb.operator_lt(ai, e.v("__an")),
                e.let("__eb", _run(e, "elem", True)),
                e.call(e.fld(e.v("__ab"), "extend"), e.call(e.fld(e.v("__eb"), "slice"), e.tup())),
                e.mb.set(ai, e.mb.operator_add(ai, e.n(1))),
            ),
        ]

    canon = e.call(e.eval_builtin("constkey_canonical"), key(e, e.fld(e.v("node"), "uid")))
    return e.seq(
        _port(e, "p_out", "output"),
        *_elem_lets(e, _first_elem(e)),
        e.let("aik", key(e, e.cat(e.s("__iby_ai"), canon))),
        e.call_m(
            e.call_m0(e.v("codec"), "relem"),
            "put",
            e.tup(
                key(e, e.fld(e.v("elem_rnet"), "uid")),
                e.list_new(
                    e.mb.types_constkey(),
                    key(e, e.fld(e.v("scope"), "uid")),
                    key(e, e.fld(e.v("p_out"), "uid")),
                    e.v("aik"),
                ),
            ),
        ),
        e.let("mode", e.fld(k, "mode")),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(0)),
            e.seq(
                _port(e, "p_len", "len"),
                *_len_lets(e, "p_len"),
                with_len(e, [*loop(), _seg_set(e, e.v("__ab"))], _checked_len(e, e.v("__an"))),
            ),
        ),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(1)),
            e.seq(
                e.let("count", e.fld(k, "count")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            *loop(),
                            e.if_only(
                                e.not_(e.eq(e.v("__an"), usize(e, lo(e, "count")))),
                                throw(e, "count", [("len", e.v("__an")), ("expected", usize(e, lo(e, "count")))]),
                            ),
                            _seg_set(e, e.v("__ab")),
                        ),
                    ),
                ),
            ),
        ),
        ret_code(e, S(e, e.seq(*loop(), _seg_set(e, e.v("__ab"))))),
    )


def _enum_write(e):
    """An enum: the value matched by variant (in place: a union hands its payload out leaving itself as it is; one
    match built as an expression, `expr_match`, so every arm's stores join the match's branches): a variant's payload
    is its scope's root (bound by the root's name), the scope written into the enum's segment, and the variant's tag
    the tag port's value (the default's tag what its tag node's port holds once its scope's values are made)."""
    expr_t = e.mb.types_expr()

    def case(*stmts):
        """A case: `stmts`."""
        return e.push(
            e.v("cases"),
            e.call(
                e.eval_builtin("expr_match_branch"),
                e.rec(p("condition", e.stage(e.lower(e.v("vname")))), p("body", e.stage(e.seq(*stmts)))),
            ),
        )

    def root(wrap):
        return e.mb.bind_key(lo(e, "vs_rk"), wrap(e.v("__pl")))

    def by_box(mk):
        """Host: the case with the payload read through its box when the variant's scope root net is held as one,
        else as it is (`mk(root)` the case over the root binding statement)."""
        return e.if_else(
            _box_has(e, e.v("vs_rnet")), mk(root(lambda x: _unboxed(e, e.v("vs_rnet"), x))), mk(root(lambda x: x))
        )

    def lit_tag(kind):
        return [e.let("__tv", _const_value(e, kind, "tt")), _A(e, "p_tag", e.v("__tv"), True)]

    return e.seq(
        _port(e, "p_tag", "tag"),
        _port(e, "p_out", "output"),
        *_type_lets(e, "p_tag", "tt"),
        *_lend_lets(e, "p_out", "po"),
        e.let("cases", e.list_new(e.mb.builtin("types", "expr_match_branch"))),
        e.foreach(
            e.fld(e.v("node"), "default"),
            "d",
            e.seq(
                *_elem_lets(e, e.fld(e.v("d"), "element"), "vs"),
                e.let("vname", e.call_m0(e.fld(e.v("d"), "variant"), "name")),
                e.let("p_dummy", ib_call(e, "port_named", e.fld(e.v("d"), "dummy"), e.s("output"))),
                by_box(
                    lambda rt: case(
                        rt,
                        e.let(
                            "__vb",
                            G(
                                e,
                                "gen_scope_tag",
                                lo(e, "codec"),
                                lo_key(e, "vs"),
                                lo_key(e, "p_dummy"),
                                lo_key(e, "scope"),
                                lo_key(e, "p_tag"),
                            ),
                        ),
                        _seg_set(e, e.v("__vb")),
                    )
                ),
            ),
        ),
        e.let("vix", e.int_of(0)),
        e.foreach(
            e.fld(e.v("node"), "variants"),
            "vr",
            e.seq(
                e.let("vname", e.call_m0(e.fld(e.v("vr"), "variant"), "name")),
                by_constv(
                    e,
                    e.fld(e.v("vr"), "tag"),
                    lambda kind: e.seq(
                        *_lits(e, kind, e.v("vix")),
                        e.if_else(
                            e.eq(e.fld(e.fld(e.v("vr"), "element"), "len"), e.int_of(0)),
                            case(
                                *lit_tag(kind), e.let("__vb", bytes_new(e)), e.call(e.fld(e.v("__vb"), "move"), e.tup())
                            ),
                            e.seq(
                                *_elem_lets(e, e.call_m(e.fld(e.v("vr"), "element"), "get", e.int_of(0)), "vs"),
                                by_box(
                                    lambda rt: case(
                                        rt,
                                        e.let("__vb", _run(e, "vs", True)),
                                        *lit_tag(kind),
                                        _seg_set(e, e.v("__vb")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
                e.incr(e.v("vix")),
            ),
        ),
        ret_code(
            e,
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(
                        e.eval_builtin("expr_match"),
                        e.rec(
                            p("loc", loc(e)),
                            p("base", e.stage(_VR(e, "p_out", "po_b"))),
                            p("element_key", e.stage(e.s("__pl"))),
                            p("cases", e.v("cases")),
                            p("fallback", e.opt_none(expr_t)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _object_write(e):
    """An object: each field's value is the field of the object's value (assigned where a field feeds a range or is
    checked against a derived value)."""
    return e.seq(
        _port(e, "p_out", "output"),
        *_type_lets(e, "p_out", "ot"),
        e.let("codes", e.list_new(code_t(e))),
        e.foreach(
            e.fld(e.v("node"), "fields"),
            "f",
            e.seq(
                e.let("fp", e.fld(e.v("f"), "port")),
                e.let("fk", key(e, e.call_m0(e.fld(e.v("f"), "field"), "name"))),
                *assign_does(e, "fp", True),
                e.if_only(
                    e.v("adoes"),
                    push_code(e, "codes", S(e, _A(e, "fp", e.mb.field(_V(e, "p_out", True), lo(e, "fk")), True))),
                ),
            ),
        ),
        ret_code(e, seq_codes(e, e.v("codes"))),
    )


# --- writing: the stream phase ---


def _stream_arms(e):
    k = e.v("__k")
    held = ret_code(e, S(e, _seg_stream(e)))
    arms = [
        (tag, held)
        for tag in ["fixed_range", "varint", "array", "enum_", "option", "sized", "captured", "call", "serial_custom"]
    ]

    def fixup(end, pos):
        """Snippet statements: the node's segment appended to the stream root's fixups (`pos` a usize; the record's
        layout: inarybay_llvm_rt's `iby_fixups_len`)."""
        return [
            e.let("__fo", e.fld(e.v("__fx"), "len")),
            e.call(e.fld(e.v("__fx"), "zeroed"), e.mb.operator_add(e.v("__fo"), e.n(FIXUP_HEAD))),
            *[
                RT(
                    e,
                    "iby_put_uint",
                    e.mb.operator_add(
                        e.mb.field(e.v("__fx"), M(e, "vec_data_key")), e.mb.operator_add(e.v("__fo"), e.n(off))
                    ),
                    usize(e, e.n(n)),
                    _false(e),
                    wrap(e, v, M(e, "t_u64")),
                )
                for off, n, v in [
                    (0, 1, _true(e) if end else _false(e)),
                    (1, 8, pos),
                    (9, 8, e.fld(field(e, state(e), "ssk"), "len")),
                ]
            ],
            e.call(e.fld(e.v("__fx"), "extend"), e.call(e.fld(field(e, state(e), "ssk"), "slice"), e.tup())),
        ]

    def with_seg(*stmts):
        return ret_code(e, S(e, e.seq(*stmts)))

    region = lambda room: throw(  # noqa: E731
        e, "region", [("len", e.fld(field(e, state(e), "ssk"), "len")), ("room", room)]
    )  # noqa: E731
    arms += [
        ("dynamic_bytes", e.seq(_port(e, "p_out", "output"), ret_code(e, S(e, _extend(e, _V(e, "p_out", True)))))),
        ("remaining_bytes", e.seq(_port(e, "p_out", "output"), ret_code(e, S(e, _extend(e, _V(e, "p_out", True)))))),
        (
            "delimited_bytes",
            e.seq(
                _port(e, "p_out", "output"),
                *lit_lets(e, e.int_of(-1)),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(_extend(e, _V(e, "p_out", True)), *_append(e, e.v("__out"), lit_ptr(e), lit_len(e))),
                    ),
                ),
            ),
        ),
        (
            "align",
            e.seq(
                e.let("al", e.fld(k, "alignment")),
                e.let("sh", e.fld(k, "shift")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__pad", _pad(e, e.fld(e.v("__out"), "len"))),
                            e.call(
                                e.fld(e.v("__out"), "zeroed"),
                                e.mb.operator_add(e.fld(e.v("__out"), "len"), e.v("__pad")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            e.seq(
                _port(e, "p_pos", "pos"),
                *_count_lets(e, "__cn", _V(e, "p_pos", True), "p_pos", True),
                e.if_else(
                    e.fld(k, "end"),
                    with_seg(
                        _count(e, "__p", "__cn"),
                        e.if_only(
                            e.mb.operator_gt(e.fld(field(e, state(e), "ssk"), "len"), e.v("__p")), region(e.v("__p"))
                        ),
                        *fixup(True, e.v("__p")),
                    ),
                    with_seg(_count(e, "__p", "__cn"), *fixup(False, e.v("__p"))),
                ),
            ),
        ),
        (
            "scan_back",
            e.seq(
                e.let("maxd", e.call_m(e.fld(k, "max_distance"), "wrap", e.mb.types_int())),
                with_seg(
                    e.if_only(
                        e.mb.operator_gt(e.fld(field(e, state(e), "ssk"), "len"), usize(e, lo(e, "maxd"))),
                        region(usize(e, lo(e, "maxd"))),
                    ),
                    *fixup(True, e.fld(field(e, state(e), "ssk"), "len")),
                ),
            ),
        ),
    ]
    return arms


# --- node functions ---


def fn_args(e, top):
    """`gen_args((codec, scope, node, mode))`: the argument record of the node's function (see ARG_MODES): a
    procedure's call `(__data, __end, __pos, <params>)` reading, `(value, <params>)` writing; a function's
    `{ctx, inputs, context, bytes_new}` and kin (`inputs`/`context` the value of a single port, a tuple
    of several, `()` for none; a custom node's read inputs taken: a dropping one moved out of its slot (the function
    owns it), a plain one copied; `bytes_new` the codec's byte vec constructor (an owner out), for a function making
    bytes or text; a custom node's `types`, `ctors` and `lists` (`model_cv`), for a function making a list, an
    object or a union value of the model; a serial function's input `data` (at the position) and `len` (what remains
    of the region), its output `out`, the segment's buffer `__w2`). `gen_results((codec, scope, node, res))`: a writing function's result stored to
    the node's inputs (one value, or each element of a tuple); `gen_spread((codec, scope, node, r))` the
    elements of the tuple `r` (a binding) stored."""
    ck = e.mb.types_constkey()

    def put(name, cv):
        return e.call_m(e.v("rf"), "put", e.tup(key(e, e.s(name)), e.eresult_ok(e.mb.types_cve(), cv)))

    def put_i(i_expr, cv):
        return e.call_m(
            e.v("rf"),
            "put",
            e.tup(
                e.call(e.eval_builtin("constkey_int"), e.call_m(i_expr, "wrap", e.mb.types_long())),
                e.eresult_ok(e.mb.types_cve(), cv),
            ),
        )

    def ctx(writing):
        return S(
            e,
            e.mb.as_(
                e.rec(
                    p("node", e.mb.field(e.call(lo(e, "nid"), e.tup()), e.n(0))),
                    p("offset", position(e, None if writing else e.v("__pos"))),
                ),
                M(e, "ctx_t"),
            ),
        )

    def tuple_cv(ports_expr, write, take=False):
        """Host: the cve of the ports' values: the value itself for one port, a tuple for several, `()` for none.
        Writing, each value is lent as its net's `lent` type (`_VR`: a dropping value read in place, an array's
        element say, is a borrow the function binds; a plain one a copy); reading, the stored value is already a
        reference or a copy (gen_val's `held`), or with `take` (a custom node's inputs: the raw form the function
        presents, which nothing reads after it) a dropping value is the function's own (`gen_take`: moved out of its
        slot, so the function moves its parts into what it yields), a plain one a copy."""

        def val(pv):
            if take:
                vty = e.call_m0(e.call_m(e.v("codec"), "info", ib_call(e, "net_of", e.v(pv))), "type")
                return e.if_else(
                    e.fld(e.call(e.mb.eval_aspect_lookup(), e.tup(vty, e.lower(e.v("drop_i")), xx(e))), "is_some"),
                    S(e, _TK(e, pv)),
                    S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, pv), e.b(False))),
                )
            if not write:
                return S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, pv), e.b(False)))
            return e.mb.labeled(
                "__lv", e.seq(*_lend_lets(e, pv, "lp"), e.mb.return_to("__lv", S(e, _VR(e, pv, "lp_b"))))
            )

        return e.mb.labeled(
            "__tv",
            e.seq(
                e.let("__ps", ports_expr),
                e.if_only(e.eq(e.fld(e.v("__ps"), "len"), e.int_of(0)), e.mb.return_to("__tv", S(e, e.tup()))),
                e.if_only(
                    e.eq(e.fld(e.v("__ps"), "len"), e.int_of(1)),
                    e.seq(
                        e.let("__p0", e.call_m(e.v("__ps"), "get", e.int_of(0))), e.mb.return_to("__tv", val("__p0"))
                    ),
                ),
                e.let("__parts", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
                e.let("__i", e.int_of(0)),
                e.foreach(
                    e.v("__ps"),
                    "__pi",
                    e.seq(
                        e.call_m(
                            e.v("__parts"),
                            "put",
                            e.tup(
                                e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("__i"), "wrap", e.mb.types_long())),
                                e.eresult_ok(e.mb.types_cve(), val("__pi")),
                            ),
                        ),
                        e.incr(e.v("__i")),
                    ),
                ),
                e.mb.return_to("__tv", record_target(e, e.v("__parts"))),
            ),
        )

    def ins(write, take=False):
        return tuple_cv(ib_call(e, "inputs_of", e.v("node")), write, take)

    def model_cv():
        """Host statements: a custom node's `types`, `ctors` and `lists` (every one a record of constants lowered in,
        empty when the model has none): `types` the llvm type of each named type of the model by name; `ctors` the
        constructors of each union's variants, by union name then variant name (a function over the payload, as
        `bytes_new` is one over `()`); `lists` the constructors of the node's list-typed ports' vecs by port name
        (`output` the value's)."""
        cve_res = e.call(e.mb.types_eresult(), e.mb.types_cve())
        true_ = e.mb.as_(e.b(True), e.mb.types_bool())
        false_ = e.mb.as_(e.b(False), e.mb.types_bool())

        def put_in(map_name, key_expr, cv):
            return e.call_m(e.v(map_name), "put", e.tup(key(e, key_expr), e.eresult_ok(e.mb.types_cve(), cv)))

        return [
            e.let("__mtypes", e.map_new(ck, cve_res)),
            e.let("__mctors", e.map_new(ck, cve_res)),
            e.foreach(
                e.call_m0(e.call_m0(e.v("gr"), "model"), "handles"),
                "__mh",
                e.seq(
                    put_in(
                        "__mtypes",
                        e.call_m0(e.v("__mh"), "name"),
                        S(e, e.lower(e.call_m(e.v("gr"), "type", e.v("__mh")))),
                    ),
                    e.match_of(
                        e.call_m0(e.v("__mh"), "kind"),
                        "__mk",
                        e.seq(),
                        p(
                            "union",
                            e.seq(
                                e.let("__mvs", e.map_new(ck, cve_res)),
                                e.foreach(
                                    e.call_m0(e.v("__mh"), "variants"),
                                    "__mv",
                                    put_in(
                                        "__mvs",
                                        e.call_m0(e.v("__mv"), "name"),
                                        S(e, e.lower(e.call_m(e.v("gr"), "ctor", e.v("__mv")))),
                                    ),
                                ),
                                put_in("__mctors", e.call_m0(e.v("__mh"), "name"), record_target(e, e.v("__mvs"))),
                            ),
                        ),
                    ),
                ),
            ),
            put("types", record_target(e, e.v("__mtypes"))),
            put("ctors", record_target(e, e.v("__mctors"))),
            e.let("__mlists", e.map_new(ck, cve_res)),
            e.foreach(
                e.fld(e.v("node"), "ports"),
                "__mp",
                e.seq(
                    e.let(
                        "__mr",
                        ib_call(
                            e,
                            "ptype_ref",
                            e.call_m(e.fld(ib_call(e, "net_of", e.v("__mp")), "type"), "get", e.int_of(0)),
                        ),
                    ),
                    e.if_only(
                        e.match_of(e.call_m0(e.v("__mr"), "view"), "__mrv", false_, p("list", true_)),
                        e.seq(
                            _info(e, "list_of", e.v("__mr"), "__mli"),
                            put_in(
                                "__mlists",
                                e.fld(e.v("__mp"), "name"),
                                S(e, e.lower(e.call_m0(e.v("__mli"), "new"))),
                            ),
                        ),
                    ),
                ),
            ),
            put("lists", record_target(e, e.v("__mlists"))),
        ]

    def ctxs(write):
        return tuple_cv(ib_call(e, "contexts_of", e.v("node")), write)

    def mode(m, *stmts):
        return e.if_only(e.eq(e.v("mode"), e.int_of(ARG_MODES[m])), e.seq(*stmts))

    rv = record_target(e, e.v("rf"))

    def params(first, write):
        """Host: the procedure's parameters, the call's elements from `first` on."""
        return [
            e.let(
                "proc",
                e.match_of(
                    e.fld(e.v("node"), "kind"),
                    "__ck",
                    e.mb.panic(e.s("inarybay-llvm: not a call node")),
                    p("call", e.fld(e.v("__ck"), "procedure")),
                ),
            ),
            e.let("pi", e.int_of(first)),
            e.foreach(
                e.fld(e.v("proc"), "params"),
                "pp",
                e.seq(
                    e.let("cp", ib_call(e, "port_named", e.v("node"), e.fld(e.v("pp"), "name"))),
                    put_i(
                        e.v("pi"),
                        S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "cp"), e.b(write))),
                    ),
                    e.incr(e.v("pi")),
                ),
            ),
        ]

    out_mut = S(e, e.mb.as_(e.v("__w2"), lo(e, "bmut")))
    # the written value, lent (the modes passing it bind its port and lend type first)
    vlets = [e.let("p_out", ib_call(e, "port_named", e.v("node"), e.s("output"))), *_lend_lets(e, "p_out", "ot")]
    value = S(e, _VR(e, "p_out", "ot_b"))
    cf_impl(
        e,
        top,
        "gen_args",
        body(
            e,
            *args(e, "gen_args", [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("mode", "int")]),
            e.let("nid", e.call_m(e.v("codec"), "id_by", key(e, e.fld(e.v("node"), "uid")))),
            e.let("gr", e.call_m0(e.v("codec"), "graph")),
            e.let("bmut", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "mut")),
            e.let("bnew", e.call_m0(e.call_m0(e.v("codec"), "bytes"), "new")),
            e.let("rf", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            # a function (not a procedure's call) can make byte vecs: the codec's constructor and adopting type
            e.if_only(
                e.mb.operator_ge(e.v("mode"), e.int_of(ARG_MODES["serial_read"])),
                put("bytes_new", S(e, lo(e, "bnew"))),
            ),
            mode(
                "call_read",
                put_i(e.int_of(0), S(e, e.v("__data"))),
                put_i(e.int_of(1), S(e, e.v("__end"))),
                put_i(e.int_of(2), S(e, e.v("__pos"))),
                *params(3, False),
            ),
            # (a procedure with no parameter takes the value alone: a call's single argument is the value itself)
            mode(
                "call_write",
                *vlets,
                *params(1, True),
                e.if_only(e.eq(e.fld(e.fld(e.v("proc"), "params"), "len"), e.int_of(0)), ret_code(e, value)),
                put_i(e.int_of(0), value),
            ),
            mode(
                "serial_read",
                put("ctx", ctx(False)),
                put("data", S(e, _here(e))),
                put("len", S(e, e.mb.operator_sub(e.v("__end"), e.v("__pos")))),
                put("inputs", ins(False)),
                put("context", ctxs(False)),
            ),
            mode(
                "serial_write",
                *vlets,
                put("ctx", ctx(True)),
                put("out", out_mut),
                put("value", value),
                put("context", ctxs(True)),
            ),
            mode(
                "custom_read",
                put("ctx", ctx(False)),
                put("inputs", ins(False, True)),
                put("context", ctxs(False)),
                *model_cv(),
            ),
            mode(
                "custom_write",
                *vlets,
                put("ctx", ctx(True)),
                put("value", value),
                put("context", ctxs(True)),
                *model_cv(),
            ),
            mode("derive", put("ctx", ctx(False)), put("context", ctxs(False))),
            mode("derive_write", put("ctx", ctx(True)), put("context", ctxs(True))),
            mode("check", put("ctx", ctx(False)), put("inputs", ctxs(False))),
            mode("computed_check", put("ctx", ctx(False)), put("inputs", ins(False)), put("context", ctxs(False))),
            mode("computed_compute", put("ctx", ctx(True)), put("context", ctxs(True))),
            ret_code(e, rv),
        ),
    )
    res = graft(e, e.v("res"))
    cf_impl(
        e,
        top,
        "gen_results",
        body(
            e,
            *args(e, "gen_results", [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("res", None)]),
            e.let("ins", ib_call(e, "inputs_of", e.v("node"))),
            e.if_only(
                e.eq(e.fld(e.v("ins"), "len"), e.int_of(1)),
                e.seq(
                    e.let("p0", e.call_m(e.v("ins"), "get", e.int_of(0))),
                    ret_code(
                        e,
                        S(e, G(e, "gen_assign", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "p0"), res, e.b(True))),
                    ),
                ),
            ),
            ret_code(
                e,
                S(
                    e,
                    e.seq(
                        e.let("__r", res),
                        G(e, "gen_spread", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "node"), e.v("__r")),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_spread",
        body(
            e,
            *args(e, "gen_spread", [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("r", None)]),
            e.let("codes", e.list_new(code_t(e))),
            e.let("i", e.int_of(0)),
            e.foreach(
                ib_call(e, "inputs_of", e.v("node")),
                "pi",
                e.seq(
                    e.let("ik", e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("i"), "wrap", e.mb.types_long()))),
                    push_code(
                        e,
                        "codes",
                        S(
                            e,
                            e.seq(
                                e.let("__ri", e.mb.field(graft(e, e.v("r")), lo(e, "ik"))),
                                G(
                                    e,
                                    "gen_assign",
                                    lo(e, "codec"),
                                    lo_key(e, "scope"),
                                    lo_key(e, "pi"),
                                    e.v("__ri"),
                                    e.b(True),
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.v("i")),
                ),
            ),
            ret_code(e, seq_codes(e, e.v("codes"))),
        ),
    )
