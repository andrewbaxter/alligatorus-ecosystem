"""inarybay-dynamic.atz, part four: each node's code: `gen_read_node`, `gen_write_node` (the value phase),
`gen_stream_node` (the stream phase), all `((codec, scope, node, io, st))`; `gen_args` and `gen_results` compose a
target function's argument record and spread its result over a node's inputs. See inarybay_dynamic.py."""

from ..eco_mb import p
from ..target_mb import body, cast_value, code_none, code_t, cv_of, graft, loc, unwrap_cve_m, xx
from .inarybay_dyn_code import (
    N,
    _bump,
    _l,
    _new_reader,
    _new_writer,
    _offset,
    _read_n,
    _seg_get,
    _seg_slot,
    _wi,
    _wl,
    ctx_value,
    elem_lets,
    first_elem,
    node_prelude,
    tuple_cv,
)
from .inarybay_dyn_gen import (
    G,
    RT,
    S,
    cell_get,
    cell_set,
    args,
    cf_impl,
    codec_spec,
    ib_call,
    key,
    lo,
    lo_key,
    push_code,
    ret_code,
    seq_codes,
    throw,
    up,
)

# gen_args modes: what the function of the node is called for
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
}


def _kind_arms(e, names_bodies):
    return [p(tag, b) for tag, b in names_bodies]


def _port(e, var, name):
    return e.let(var, ib_call(e, "port_named", e.v("node"), e.s(name)))


def _ntype(e, L, port_var, bind):
    return e.let(bind, L.call("net_type", e.v("codec"), ib_call(e, "net_of", e.v(port_var))))


def _make(e, payload):
    """In a snippet: the union value of the variant `vh` over `payload` (themodel-dynamic's `make`)."""
    return e.call(up(e, e.fld(e.v("tmd"), "make")), e.tup(lo(e, "g"), lo(e, "vh"), payload))


CONSTV_KINDS = ["int", "bool", "str", "bytes"]


def _cond_expr(e, kind, value):
    """In a snippet: `value` equals the constant `tvv` (lowered) of the constv kind `kind`."""
    if kind == "int":
        return e.eq(_wl(e, value), lo(e, "tvv"))
    if kind == "bytes":
        return RT(e, "bytes_eq", value, lo(e, "tvv"))
    return e.eq(value, lo(e, "tvv"))


def _by_constv(e, build, L=None):
    """Host: `build(kind)` (a host expression) for the kind of the constv `tv`, its value bound as `tvv`; with `L`
    the match yields `build`'s value (a valued block per arm)."""

    def arm(kind):
        bind = e.let("tvv", e.fld(e.v("__tv"), "v"))
        if L is None:
            return e.seq(bind, build(kind))
        return L.block("__cb", bind, build(kind))

    return e.match_of(e.v("tv"), "__tv", None, *[p(kind, arm(kind)) for kind in CONSTV_KINDS])


def _tag_cond(e, L, tag_val):
    """Host: the cve of the condition that the tag value (a self-contained snippet expression) equals the variant's
    tag (`tv` bound, a constv)."""
    return _by_constv(e, lambda kind: S(e, _cond_expr(e, kind, tag_val)), L)


def _tag_literal(e, L, type_var):
    """Host: the cve of the constant `tv` (a constv) as a value of the type bound as `type_var`."""
    lits = {
        "int": lambda: S(e, e.mb.as_(lo(e, "tvv"), lo(e, type_var))),
        "bool": lambda: S(e, lo(e, "tvv")),
        "str": lambda: S(e, e.mb.as_(lo(e, "tvv"), e.mb.types_string())),
        "bytes": lambda: S(e, lo(e, "tvv")),
    }
    return _by_constv(e, lambda kind: lits[kind](), L)


def _checked_len(e, L, nn, port_var, n_expr):
    """Snippet statements assigning the length `n_expr` (an int) to the length port, a range error when it does not
    fit the port's integer (host lets `lsigned`, `lbits`, `lt` bound by `_len_lets`)."""
    return [
        e.let("__n", _wl(e, n_expr)),
        e.if_only(
            e.not_(RT(e, "fits", e.v("__n"), lo(e, "lbits"), lo(e, "lsigned"))),
            throw(e, L, "range", e.cat(e.s("length "), e.to_str(e.v("__n")), e.s(" doesn't fit in the length field"))),
        ),
        e.let("__lv", e.call_m(e.v("__n"), "wrap", lo(e, "lt"))),
        nn.assign(port_var, e.v("__lv"), True),
    ]


def _len_lets(e, L, port_var):
    """Host lets for a length port: its assignment `lmode`, its int's `lsigned`, `lbits` and type `lt`."""
    return [
        e.let("lmode", ib_call(e, "assign_mode", e.v(port_var), L.true())),
        _ntype(e, L, port_var, "lt"),
        e.let(
            "__lr",
            e.call_m0(ib_call(e, "ptype_ref", L.first(e.fld(ib_call(e, "net_of", e.v(port_var)), "type"))), "view"),
        ),
        e.let(
            "lsigned",
            e.match_of(
                e.v("__lr"),
                "__li",
                L.panic(e.s("a length that is not an integer")),
                p("int", e.fld(e.v("__li"), "signed")),
            ),
        ),
        e.let(
            "lbits",
            e.match_of(
                e.v("__lr"),
                "__li",
                L.panic(e.s("a length that is not an integer")),
                p("int", e.fld(e.v("__li"), "bits")),
            ),
        ),
    ]


def _with_len(e, L, base_stmts, len_stmts):
    """Host: the code of `base_stmts`, plus `len_stmts` when the length port's assignment does anything (the
    crate drops the check with the assignment)."""
    return e.if_else(
        e.eq(e.v("lmode"), e.int_of(0)),
        ret_code(e, S(e, e.seq(*base_stmts))),
        ret_code(e, S(e, e.seq(*base_stmts, *len_stmts))),
    )


def _fn_call(e, L, fn_field, mode, io_expr=None, result=True):
    """Snippet: the node's function `fn_field` (of the kind payload, a host-lowered value bound as `fn_<field>`)
    called with the argument record of `mode`."""
    io = graft(e, e.v("io")) if io_expr is None else io_expr
    call = e.call(
        lo(e, "fn_" + fn_field),
        G(
            e,
            "gen_args",
            lo(e, "codec"),
            lo_key(e, "scope"),
            lo_key(e, "node"),
            graft(e, e.v("st")),
            io,
            e.n(ARG_MODES[mode]),
        ),
    )
    return call


def read_node(e, L, top):
    nn = N(e, L)
    io, st = nn.io, nn.st
    k = e.v("__k")
    nothing = ret_code(e, S(e, e.seq()))
    elem = first_elem(e)

    def nest_read(io_expr, offset=None):
        return [*nn.nest_state("elem", "init", offset), nn.run("elem", io_expr, False)]

    arms = [
        (
            "fixed_range",
            e.seq(
                e.let("len", e.fld(k, "len")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__b", _read_n(e, L, io, lo(e, "len"), st)),
                            _seg_slot(e, L, st, e.v("__b")),
                            _bump(e, st, lo(e, "len")),
                        ),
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
                            e.let("__pad", _pad(e, st)),
                            e.if_only(
                                e.mb.operator_gt(e.v("__pad"), e.int_of(0)),
                                e.seq(e.let("__x", _read_n(e, L, io, e.v("__pad"), st)), _bump(e, st, e.v("__pad"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__n", _wi(e, nn.val("p_len"))),
                            e.let("__v", _read_n(e, L, io, e.v("__n"), st)),
                            _bump(e, st, e.v("__n")),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "delimited_bytes",
            e.seq(
                e.let("delim", e.fld(k, "delimiter")),
                _port(e, "p_out", "output"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let(
                                "__v",
                                e.match_of(
                                    e.call_m(io, "read_delimited", lo(e, "delim")),
                                    "__rb",
                                    None,
                                    p("some", e.v("__rb")),
                                    p(
                                        "none",
                                        throw(e, L, "eof", e.s("the input ended before the delimiter"), _offset(e, st)),
                                    ),
                                ),
                            ),
                            _bump(e, st, e.mb.operator_add(e.fld(e.v("__v"), "len"), e.fld(lo(e, "delim"), "len"))),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            e.seq(
                _port(e, "p_out", "output"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__v", e.call_m(io, "read_all", e.tup())),
                            _bump(e, st, e.fld(e.v("__v"), "len")),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "varint",
            e.seq(
                _port(e, "p_out", "output"),
                _ntype(e, L, "p_out", "ot"),
                e.let("zig", e.fld(k, "zigzag")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__r", RT(e, "varint_read", io)),
                            e.if_only(
                                e.eq(e.fld(e.v("__r"), "status"), e.int_of(1)),
                                throw(e, L, "eof", e.s("the input ended in a varint"), _offset(e, st)),
                            ),
                            e.if_only(
                                e.eq(e.fld(e.v("__r"), "status"), e.int_of(2)),
                                throw(e, L, "varint", e.s("a varint overflows 64 bits"), _offset(e, st)),
                            ),
                            _bump(e, st, e.fld(e.v("__r"), "len")),
                            e.let(
                                "__v",
                                e.call_m(
                                    e.if_else(
                                        lo(e, "zig"),
                                        RT(e, "zigzag_decode", e.fld(e.v("__r"), "value")),
                                        e.fld(e.v("__r"), "value"),
                                    ),
                                    "wrap",
                                    lo(e, "ot"),
                                ),
                            ),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("array", _read_array(e, L, nn, k, elem, nest_read)),
        ("enum_", _read_enum(e, L, nn, k)),
        (
            "option",
            e.seq(
                _port(e, "p_present", "present"),
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                _ntype(e, L, "rp", "et"),
                ret_code(
                    e,
                    S(
                        e,
                        e.if_else(
                            nn.val("p_present"),
                            e.seq(
                                *nest_read(io),
                                e.mb.set(_offset(e, st), _offset(e, e.v("__st2"))),
                                e.let("__x", nn.elem_val("elem", "rp")),
                                e.let("__v", e.call_m(e.call(e.mb.types_option(), lo(e, "et")), "some", e.v("__x"))),
                                nn.assign("p_out", e.v("__v"), False),
                            ),
                            e.seq(
                                e.let("__v", e.call_m(e.call(e.mb.types_option(), lo(e, "et")), "none", e.tup())),
                                nn.assign("p_out", e.v("__v"), False),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("sized", _read_sized(e, L, nn, elem, nest_read)),
        (
            "captured",
            e.seq(
                _port(e, "p_bytes", "bytes"),
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__start", e.call_m0(io, "pos")),
                            *nest_read(io),
                            e.mb.set(_offset(e, st), _offset(e, e.v("__st2"))),
                            e.let(
                                "__cb",
                                RT(
                                    e,
                                    "sublist",
                                    e.call_m0(io, "data"),
                                    e.v("__start"),
                                    e.mb.operator_sub(e.call_m0(io, "pos"), e.v("__start")),
                                ),
                            ),
                            nn.assign("p_bytes", e.v("__cb"), False),
                            e.let("__x", nn.elem_val("elem", "rp")),
                            nn.assign("p_out", e.v("__x"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("at", _read_at(e, L, nn, k, elem, nest_read)),
        ("scan_back", _read_scan(e, L, nn, k, elem)),
        (
            "call",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_read", e.call_m(e.v("codec"), "pread", e.fld(k, "procedure"))),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__res", _fn_call(e, L, "read", "call_read")),
                            e.mb.set(_offset(e, st), e.fld(e.v("__res"), "offset")),
                            e.let("__v", e.fld(e.v("__res"), "value")),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_read", e.fld(k, "read")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__before", e.call_m0(io, "pos")),
                            e.let("__v", _fn_call(e, L, "read", "serial_read")),
                            _bump(e, st, e.mb.operator_sub(e.call_m0(io, "pos"), e.v("__before"))),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_read", e.fld(k, "read")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__v", _fn_call(e, L, "read", "custom_read")), nn.assign("p_out", e.v("__v"), False)
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_code", e.fld(k, "code")),
                ret_code(
                    e,
                    S(e, e.seq(e.let("__v", _fn_call(e, L, "code", "derive")), nn.assign("p_out", e.v("__v"), False))),
                ),
            ),
        ),
        ("check", e.seq(e.let("fn_code", e.fld(k, "code")), ret_code(e, S(e, _fn_call(e, L, "code", "check"))))),
        (
            "computed",
            e.seq(e.let("fn_check", e.fld(k, "check")), ret_code(e, S(e, _fn_call(e, L, "check", "computed_check")))),
        ),
        (
            "assert_eq",
            e.seq(
                _port(e, "p_a", "a"),
                _port(e, "p_b", "b"),
                e.let("netk", key(e, e.fld(ib_call(e, "net_of", e.v("p_a")), "uid"))),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__a", nn.val("p_a")),
                            e.let("__b", nn.val("p_b")),
                            e.if_only(
                                e.not_(G(e, "gen_eq", lo(e, "codec"), lo(e, "netk"), e.v("__a"), e.v("__b"))),
                                throw(e, L, "mismatch", e.s("the two values differ"), _offset(e, st)),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            e.seq(
                _port(e, "p_in", "input"),
                e.let("tv", e.fld(k, "value")),
                _by_constv(
                    e,
                    lambda kind: ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__cv", nn.val("p_in")),
                                e.if_only(
                                    e.not_(_cond_expr(e, kind, e.v("__cv"))),
                                    throw(e, L, "magic", e.s("magic value mismatch"), _offset(e, st)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _read_object(e, L, nn, k)),
        ("int", _read_int(e, L, nn, k)),
        (
            "bool_",
            e.seq(
                _port(e, "p_in", "int"),
                _port(e, "p_out", "output"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__v", e.not_(e.eq(_wl(e, nn.val("p_in")), _l(e, 0)))),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _read_float(e, L, nn, k)),
        (
            "string_utf8",
            e.seq(
                _port(e, "p_in", "bytes"),
                _port(e, "p_out", "output"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let(
                                "__v",
                                e.match_of(
                                    RT(e, "text", nn.val("p_in")),
                                    "__tx",
                                    None,
                                    p("some", e.v("__tx")),
                                    p("none", throw(e, L, "utf8", e.s("invalid utf8"), _offset(e, st))),
                                ),
                            ),
                            nn.assign("p_out", e.v("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        e,
        top,
        "gen_read_node",
        body(
            e,
            *node_prelude(e, L, "gen_read_node"),
            e.match_of(e.fld(e.v("node"), "kind"), "__k", nothing, *_kind_arms(e, arms)),
        ),
    )


def _pad(e, st):
    """In a snippet: the padding to the alignment (`al`, `sh` bound) from the scope's start."""
    rel = e.mb.operator_sub(_offset(e, st), e.mb.field(st, e.s("start")))
    return e.mb.operator_mod(
        e.mb.operator_sub(lo(e, "al"), e.mb.operator_mod(e.mb.operator_add(rel, lo(e, "sh")), lo(e, "al"))),
        lo(e, "al"),
    )


def _read_array(e, L, nn, k, elem, nest_read):
    io, st = nn.io, nn.st
    step = [
        *nest_read(io),
        e.mb.set(_offset(e, st), _offset(e, e.v("__st2"))),
        e.push(e.v("__out"), nn.elem_val("elem", "rp")),
    ]
    finish = [e.let("__v", e.v("__out")), nn.assign("p_out", e.v("__v"), False)]
    start = e.let("__out", e.call_m(e.call(e.mb.types_list(), lo(e, "et")), "new", e.tup()))

    def code(*loop):
        return ret_code(e, S(e, e.seq(start, *loop, *finish)))

    return e.seq(
        _port(e, "p_out", "output"),
        *elem_lets(e, L, elem),
        _ntype(e, L, "rp", "et"),
        e.let("mode", e.fld(k, "mode")),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(0)),
            e.seq(
                _port(e, "p_len", "len"),
                code(e.let("__n", _wi(e, nn.val("p_len"))), L.for_range("__l", "__i", e.v("__n"), *step)),
            ),
        ),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(1)),
            e.seq(e.let("count", e.fld(k, "count")), code(L.for_range("__l", "__i", lo(e, "count"), *step))),
        ),
        e.if_only(e.eq(e.v("mode"), e.int_of(2)), code(L.while_("__l", e.not_(e.call_m0(io, "at_eof")), *step))),
        # until: the element scope's stop predicate, read after each element (that element included)
        e.let("p_stop", ib_call(e, "port_named", L.first(e.fld(e.v("elem"), "nodes")), e.s("stop"))),
        code(
            L.while_(
                "__l",
                L.true(),
                *step,
                e.let("__stop", nn.elem_val("elem", "p_stop")),
                e.if_only(e.v("__stop"), e.mb.return_label("__l")),
            )
        ),
    )


def _read_enum(e, L, nn, k):
    io, st = nn.io, nn.st

    def arm(with_dummy):
        stmts = [e.let("__tag", nn.val("p_tag")), *nn.nest_state("vs", "init")]
        if with_dummy:
            stmts.append(nn.assign("p_dummy", e.v("__tag"), False, st=e.v("__st2"), scope_var="vs"))
        stmts += [
            nn.run("vs", io, False),
            e.mb.set(_offset(e, st), _offset(e, e.v("__st2"))),
            e.let("__pl", nn.elem_val("vs", "vrp")),
            e.let("__u", _make(e, e.v("__pl"))),
            nn.assign("p_out", e.v("__u"), False),
        ]
        return e.seq(*stmts)

    unit_arm = e.seq(e.let("__u", _make(e, e.tup())), nn.assign("p_out", e.v("__u"), False))
    vs_lets = lambda vs_expr: [  # noqa: E731
        e.let("vs", vs_expr),
        e.let("init", S(e, G(e, "gen_init", lo(e, "codec"), lo_key(e, "vs")))),
        e.let("vrp", ib_call(e, "root_port", e.v("vs"))),
    ]
    return e.seq(
        _port(e, "p_tag", "tag"),
        _port(e, "p_out", "output"),
        e.let("pst", e.call_m(e.v("codec"), "state", e.v("scope"))),
        e.let("rest", L.new_list(e.mb.types_cve())),
        e.if_else(
            L.nonempty(e.fld(e.v("node"), "default")),
            e.seq(
                e.let("d", L.first(e.fld(e.v("node"), "default"))),
                *vs_lets(e.fld(e.v("d"), "element")),
                e.let("vh", e.fld(e.v("d"), "variant")),
                e.let("p_dummy", ib_call(e, "port_named", e.fld(e.v("d"), "dummy"), e.s("output"))),
                e.push(e.v("rest"), S(e, arm(True))),
            ),
            e.push(
                e.v("rest"),
                S(
                    e,
                    e.seq(
                        e.let("__tag", nn.val("p_tag")), throw(e, L, "tag", e.s("unknown variant tag"), _offset(e, st))
                    ),
                ),
            ),
        ),
        # the variants checked in order (the chain is built from the last)
        e.let("vars", e.fld(e.v("node"), "variants")),
        e.let("vi", e.mb.operator_sub(L.length(e.v("vars")), e.int_of(1))),
        L.while_(
            "__vl",
            e.mb.operator_ge(e.v("vi"), e.int_of(0)),
            e.let("vr", L.get(e.v("vars"), e.v("vi"))),
            e.let("vh", e.fld(e.v("vr"), "variant")),
            e.let("tv", e.fld(e.v("vr"), "tag")),
            e.let("cond", _tag_cond(e, L, nn.val("p_tag"))),
            e.let("tail", L.first(e.v("rest"))),
            e.if_else(
                L.empty(e.fld(e.v("vr"), "element")),
                L.set_at(
                    e.v("rest"), e.int_of(0), S(e, e.if_else(graft(e, e.v("cond")), unit_arm, graft(e, e.v("tail"))))
                ),
                e.seq(
                    *vs_lets(L.first(e.fld(e.v("vr"), "element"))),
                    L.set_at(
                        e.v("rest"),
                        e.int_of(0),
                        S(e, e.if_else(graft(e, e.v("cond")), arm(False), graft(e, e.v("tail")))),
                    ),
                ),
            ),
            e.mb.set(e.v("vi"), e.mb.operator_sub(e.v("vi"), e.int_of(1))),
        ),
        ret_code(e, L.first(e.v("rest"))),
    )


def _read_sized(e, L, nn, elem, nest_read):
    io, st = nn.io, nn.st

    def code(consumed):
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__n", _wi(e, nn.val("p_len"))),
                    e.let("__b", _read_n(e, L, io, e.v("__n"), st)),
                    e.let("__r2", _new_reader(e, e.v("__b"))),
                    *nest_read(e.v("__r2")),
                    e.let("__c", consumed),
                    e.if_only(
                        e.not_(e.eq(e.v("__c"), e.v("__n"))),
                        throw(
                            e,
                            L,
                            "unconsumed",
                            e.cat(
                                e.s("sized region not fully consumed: "),
                                e.to_str(e.v("__c")),
                                e.s(" of "),
                                e.to_str(e.v("__n")),
                                e.s(" bytes read"),
                            ),
                            _offset(e, st),
                        ),
                    ),
                    e.mb.set(_offset(e, st), _offset(e, e.v("__st2"))),
                    e.let("__x", nn.elem_val("elem", "rp")),
                    nn.assign("p_out", e.v("__x"), False),
                ),
            ),
        )

    r2 = e.v("__r2")
    return e.seq(
        _port(e, "p_len", "len"),
        _port(e, "p_out", "output"),
        *elem_lets(e, L, elem),
        e.if_else(
            ib_call(e, "seeks_from_end", e.v("elem")),
            code(e.mb.operator_add(e.call_m0(r2, "pos"), e.call_m0(r2, "end_tail"))),
            code(e.call_m0(r2, "pos")),
        ),
    )


def _read_at(e, L, nn, k, elem, nest_read):
    io, st = nn.io, nn.st

    def code(end, iso):
        stmts = [e.let("__p0", _wi(e, nn.val("p_pos"))), e.let("__saved", e.call_m0(io, "pos"))]
        if end:
            if iso:
                stmts.append(e.call_m(io, "tail_at_least", e.v("__p0")))
            stmts += [
                e.let("__p", e.mb.operator_sub(e.call_m0(io, "len"), e.v("__p0"))),
                e.if_only(
                    e.mb.operator_lt(e.v("__p"), e.int_of(0)),
                    throw(e, L, "eof", e.s("a region starts before the start of the stream"), _offset(e, st)),
                ),
            ]
        else:
            stmts.append(e.let("__p", e.v("__p0")))
        stmts += [
            e.call_m(io, "seek", e.v("__p")),
            *nest_read(io, e.v("__p")),
            e.call_m(io, "seek", e.v("__saved")),
            e.let("__x", nn.elem_val("elem", "rp")),
            nn.assign("p_out", e.v("__x"), False),
        ]
        return ret_code(e, S(e, e.seq(*stmts)))

    return e.seq(
        _port(e, "p_pos", "pos"),
        _port(e, "p_out", "output"),
        *elem_lets(e, L, elem),
        e.let("iso", ib_call(e, "is_isolated", ib_call(e, "stream_root", e.v("scope")))),
        e.if_else(
            e.fld(k, "end"),
            e.if_else(e.v("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _read_scan(e, L, nn, k, elem):
    io, st = nn.io, nn.st
    err_t = up(e, e.fld(e.v("err_r"), "type"))

    def code(iso):
        siglen = e.fld(lo(e, "sig"), "len")
        stmts = [
            e.let("__saved", e.call_m0(io, "pos")),
            e.let("__len", e.call_m0(io, "len")),
            e.let(
                "__start",
                e.if_else(
                    e.mb.operator_gt(e.v("__len"), lo(e, "maxd")),
                    e.mb.operator_sub(e.v("__len"), lo(e, "maxd")),
                    e.int_of(0),
                ),
            ),
            e.let(
                "__win",
                RT(
                    e, "sublist", e.call_m0(io, "data"), e.v("__start"), e.mb.operator_sub(e.v("__len"), e.v("__start"))
                ),
            ),
            e.let("__found", e.rec(p("v", e.int_of(-1)))),
            e.let(
                "__next",
                e.rec(p("v", e.mb.operator_add(e.mb.operator_sub(e.fld(e.v("__win"), "len"), siglen), e.int_of(1)))),
            ),
            e.let("__val", e.rec(p("v", e.call_m(e.call(e.mb.types_option(), lo(e, "et")), "none", e.tup())))),
            L.while_(
                "__scan",
                e.mb.operator_lt(e.fld(e.v("__found"), "v"), e.int_of(0)),
                e.let("__i", RT(e, "find_back", e.v("__win"), lo(e, "sig"), e.fld(e.v("__next"), "v"))),
                e.if_only(e.mb.operator_lt(e.v("__i"), e.int_of(0)), e.mb.return_label("__scan")),
                e.mb.set(e.fld(e.v("__next"), "v"), e.v("__i")),
                e.let("__at", e.mb.operator_add(e.v("__i"), siglen)),
                e.let(
                    "__r2",
                    _new_reader(
                        e,
                        RT(
                            e,
                            "sublist",
                            e.v("__win"),
                            e.v("__at"),
                            e.mb.operator_sub(e.fld(e.v("__win"), "len"), e.v("__at")),
                        ),
                    ),
                ),
                *nn.nest_state("elem", "init", e.mb.operator_add(e.v("__start"), e.v("__at"))),
                # a candidate that fails to parse (or leaves bytes after the region) is passed over
                e.mb.try_catch_finally(
                    e.seq(
                        nn.run("elem", e.v("__r2"), False),
                        e.if_only(
                            e.not_(e.eq(e.call_m0(e.v("__r2"), "pos"), e.call_m0(e.v("__r2"), "len"))),
                            throw(e, L, "unconsumed", e.s("bytes after the scanned region"), _offset(e, e.v("__st2"))),
                        ),
                        e.let("__x", nn.elem_val("elem", "rp")),
                        e.mb.set(
                            e.fld(e.v("__val"), "v"),
                            e.call_m(e.call(e.mb.types_option(), lo(e, "et")), "some", e.v("__x")),
                        ),
                        e.mb.set(e.fld(e.v("__found"), "v"), e.v("__i")),
                    ),
                    ("__e", err_t, e.seq()),
                    None,
                ),
            ),
            e.if_only(
                e.mb.operator_lt(e.fld(e.v("__found"), "v"), e.int_of(0)),
                throw(e, L, "not_found", e.s("no valid match for the signature near the end"), _offset(e, st)),
            ),
        ]
        if iso:
            stmts.append(
                e.call_m(
                    io,
                    "tail_at_least",
                    e.mb.operator_sub(e.mb.operator_sub(e.v("__len"), e.v("__start")), e.fld(e.v("__found"), "v")),
                )
            )
        stmts += [
            e.call_m(io, "seek", e.v("__saved")),
            e.let(
                "__y",
                e.match_of(
                    e.fld(e.v("__val"), "v"),
                    "__yv",
                    None,
                    p("some", e.v("__yv")),
                    p("none", e.mb.panic(e.s("inarybay-dynamic: scan without a value"))),
                ),
            ),
            nn.assign("p_out", e.v("__y"), False),
        ]
        return ret_code(e, S(e, e.seq(*stmts)))

    return e.seq(
        _port(e, "p_out", "output"),
        *elem_lets(e, L, elem),
        _ntype(e, L, "rp", "et"),
        e.let("sig", e.fld(k, "signature")),
        e.let("maxd", e.call_m(e.fld(k, "max_distance"), "wrap", e.mb.types_int())),
        e.if_else(ib_call(e, "is_isolated", ib_call(e, "stream_root", e.v("scope"))), code(True), code(False)),
    )


def _read_object(e, L, nn, k):
    ck = e.mb.types_constkey()
    return e.seq(
        _port(e, "p_out", "output"),
        e.let("fields", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
        e.foreach(
            e.fld(e.v("node"), "fields"),
            "f",
            e.seq(
                e.let("fp", e.fld(e.v("f"), "port")),
                e.call_m(
                    e.v("fields"),
                    "put",
                    e.tup(
                        key(e, e.call_m0(e.fld(e.v("f"), "field"), "name")),
                        e.eresult_ok(e.mb.types_cve(), S(e, nn.val("fp"))),
                    ),
                ),
            ),
        ),
        e.let(
            "rec",
            unwrap_cve_m(
                e,
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    e.call_m(e.v("g"), "type", e.fld(k, "type")),
                    cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("fields"))),
                ),
            ),
        ),
        ret_code(e, S(e, e.seq(e.let("__o", graft(e, e.v("rec"))), nn.assign("p_out", e.v("__o"), False)))),
    )


def _read_int(e, L, nn, k):
    def bytes_code():
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let(
                        "__v",
                        e.call_m(
                            RT(
                                e,
                                "int_from_bytes",
                                nn.val("p_in"),
                                e.int_of(0),
                                lo(e, "n"),
                                lo(e, "big"),
                                lo(e, "signed"),
                            ),
                            "wrap",
                            lo(e, "ot"),
                        ),
                    ),
                    nn.assign("p_out", e.v("__v"), False),
                ),
            ),
        )

    def bits_code(signed):
        raw = e.v("__raw")
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__raw", _wl(e, nn.val("p_in"))),
                    e.let(
                        "__v", e.call_m(RT(e, "sign_extend", raw, lo(e, "n")) if signed else raw, "wrap", lo(e, "ot"))
                    ),
                    nn.assign("p_out", e.v("__v"), False),
                ),
            ),
        )

    return e.seq(
        _port(e, "p_in", "input"),
        _port(e, "p_out", "output"),
        _ntype(e, L, "p_out", "ot"),
        e.let("big", e.fld(k, "big")),
        e.let("signed", e.fld(k, "signed")),
        e.match_of(
            L.first(e.fld(ib_call(e, "net_of", e.v("p_in")), "type")),
            "__it",
            L.panic(e.s("int "), e.v("nid"), e.s(" input must be bytes or bits")),
            p("bytes", e.seq(e.let("n", e.fld(e.v("__it"), "n")), bytes_code())),
            p(
                "bits",
                e.seq(e.let("n", e.fld(e.v("__it"), "n")), e.if_else(e.v("signed"), bits_code(True), bits_code(False))),
            ),
        ),
    )


def _read_float(e, L, nn, k):
    def code(n):
        raw = RT(e, "int_from_bytes", nn.val("p_in"), e.int_of(0), e.int_of(n), lo(e, "big"), L.false())
        value = RT(e, "float_from_bits", _wi(e, raw)) if n == 4 else RT(e, "double_from_bits", raw)
        return ret_code(e, S(e, e.seq(e.let("__v", value), nn.assign("p_out", e.v("__v"), False))))

    return e.seq(
        _port(e, "p_in", "bytes"),
        _port(e, "p_out", "output"),
        e.let("big", e.fld(k, "big")),
        e.match_of(
            L.first(e.fld(ib_call(e, "net_of", e.v("p_in")), "type")),
            "__it",
            L.panic(e.s("float input must be 4 or 8 bytes")),
            p("bytes", e.if_else(e.eq(e.fld(e.v("__it"), "n"), e.int_of(4)), code(4), code(8))),
        ),
    )


def write_node(e, L, top):
    nn = N(e, L)
    st = nn.st
    k = e.v("__k")
    nothing = ret_code(e, S(e, e.seq()))
    elem = first_elem(e)
    empty = L.new_list(L.ubyte_t())

    def nest_write(payload, w):
        """Snippet statements: the element scope run into `w` with its root taking `payload`."""
        return [
            *nn.nest_write_state("init"),
            nn.assign("rp", payload, True, st=e.v("__st2"), scope_var="elem"),
            nn.run("elem", w, True),
        ]

    w2 = e.v("__w2")
    new_w = e.let("__w2", _new_writer(e, L))
    arms = [
        (
            "dynamic_bytes",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                *_len_lets(e, L, "p_len"),
                _with_len(
                    e,
                    L,
                    [e.let("__b", nn.val("p_out")), _seg_slot(e, L, st, e.v("__b"))],
                    _checked_len(e, L, nn, "p_len", e.fld(e.v("__b"), "len")),
                ),
            ),
        ),
        (
            "delimited_bytes",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("delim", e.fld(k, "delimiter")),
                ret_code(e, S(e, _seg_slot(e, L, st, RT(e, "concat", nn.val("p_out"), lo(e, "delim"))))),
            ),
        ),
        (
            "remaining_bytes",
            e.seq(_port(e, "p_out", "output"), ret_code(e, S(e, _seg_slot(e, L, st, nn.val("p_out"))))),
        ),
        (
            "varint",
            e.seq(
                _port(e, "p_out", "output"),
                e.if_else(
                    e.fld(k, "zigzag"),
                    ret_code(
                        e,
                        S(
                            e,
                            _seg_slot(e, L, st, RT(e, "varint_bytes", RT(e, "zigzag_encode", _wl(e, nn.val("p_out"))))),
                        ),
                    ),
                    ret_code(e, S(e, _seg_slot(e, L, st, RT(e, "varint_bytes", _wl(e, nn.val("p_out")))))),
                ),
            ),
        ),
        ("array", _write_array(e, L, nn, k, elem, nest_write)),
        ("enum_", _write_enum(e, L, nn, k)),
        (
            "option",
            e.seq(
                _port(e, "p_present", "present"),
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                ret_code(
                    e,
                    S(
                        e,
                        e.match_of(
                            nn.val("p_out"),
                            "__x",
                            None,
                            p(
                                "some",
                                e.seq(
                                    new_w,
                                    *nest_write(e.v("__x"), w2),
                                    _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
                                    e.let("__t", L.true()),
                                    nn.assign("p_present", e.v("__t"), True),
                                ),
                            ),
                            p(
                                "none",
                                e.seq(
                                    _seg_slot(e, L, st, empty),
                                    e.let("__f", L.false()),
                                    nn.assign("p_present", e.v("__f"), True),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "sized",
            e.seq(
                _port(e, "p_len", "len"),
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                *_len_lets(e, L, "p_len"),
                _with_len(
                    e,
                    L,
                    [
                        e.let("__x", nn.val("p_out")),
                        new_w,
                        *nest_write(e.v("__x"), w2),
                        e.let("__b", e.call_m0(w2, "bytes")),
                        _seg_slot(e, L, st, e.v("__b")),
                    ],
                    _checked_len(e, L, nn, "p_len", e.fld(e.v("__b"), "len")),
                ),
            ),
        ),
        (
            "captured",
            e.seq(
                _port(e, "p_bytes", "bytes"),
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(e.v("__x"), w2),
                            e.let("__b", e.call_m0(w2, "bytes")),
                            _seg_slot(e, L, st, e.v("__b")),
                            nn.assign("p_bytes", e.v("__b"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            e.seq(
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(e.v("__x"), w2),
                            _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            e.seq(
                _port(e, "p_out", "output"),
                *elem_lets(e, L, elem),
                e.let("sig", e.fld(k, "signature")),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(e.v("__x"), w2),
                            _seg_slot(e, L, st, RT(e, "concat", lo(e, "sig"), e.call_m0(w2, "bytes"))),
                        ),
                    ),
                ),
            ),
        ),
        (
            "call",
            e.seq(
                e.let("fn_write", e.call_m(e.v("codec"), "pwrite", e.fld(k, "procedure"))),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            new_w,
                            _fn_call(e, L, "write", "call_write", w2),
                            _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            e.seq(
                e.let("fn_write", e.fld(k, "write")),
                e.if_else(
                    L.empty(ib_call(e, "inputs_of", e.v("node"))),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                new_w,
                                _fn_call(e, L, "write", "serial_write", w2),
                                _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
                            ),
                        ),
                    ),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                new_w,
                                e.let("__res", _fn_call(e, L, "write", "serial_write", w2)),
                                _results(e, L, e.v("__res")),
                                _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            e.seq(
                e.let("fn_write", e.fld(k, "write")),
                e.if_else(
                    L.empty(ib_call(e, "inputs_of", e.v("node"))),
                    ret_code(e, S(e, _fn_call(e, L, "write", "custom_write"))),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__res", _fn_call(e, L, "write", "custom_write")), _results(e, L, e.v("__res"))
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            e.seq(
                _port(e, "p_out", "output"),
                e.let("fn_code", e.fld(k, "code")),
                ret_code(
                    e, S(e, e.seq(e.let("__v", _fn_call(e, L, "code", "derive")), nn.assign("p_out", e.v("__v"), True)))
                ),
            ),
        ),
        (
            "computed",
            e.seq(
                e.let("fn_compute", e.fld(k, "compute")),
                e.if_else(
                    L.empty(ib_call(e, "inputs_of", e.v("node"))),
                    ret_code(e, S(e, _fn_call(e, L, "compute", "computed_compute"))),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__res", _fn_call(e, L, "compute", "computed_compute")),
                                _results(e, L, e.v("__res")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            e.seq(
                _port(e, "p_in", "input"),
                _ntype(e, L, "p_in", "it"),
                e.let("tv", e.fld(k, "value")),
                e.let("lit", _tag_literal(e, L, "it")),
                ret_code(e, S(e, e.seq(e.let("__v", graft(e, e.v("lit"))), nn.assign("p_in", e.v("__v"), True)))),
            ),
        ),
        ("object", _write_object(e, L, nn)),
        ("int", _write_int(e, L, nn, k)),
        (
            "bool_",
            e.seq(
                _port(e, "p_in", "int"),
                _port(e, "p_out", "output"),
                _ntype(e, L, "p_in", "it"),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__v", e.call_m(e.if_else(nn.val("p_out"), _l(e, 1), _l(e, 0)), "wrap", lo(e, "it"))),
                            nn.assign("p_in", e.v("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _write_float(e, L, nn, k)),
        (
            "string_utf8",
            e.seq(
                _port(e, "p_in", "bytes"),
                _port(e, "p_out", "output"),
                ret_code(
                    e, S(e, e.seq(e.let("__b", RT(e, "utf8", nn.val("p_out"))), nn.assign("p_in", e.v("__b"), True)))
                ),
            ),
        ),
    ]
    cf_impl(
        e,
        top,
        "gen_write_node",
        body(
            e,
            *node_prelude(e, L, "gen_write_node"),
            e.match_of(e.fld(e.v("node"), "kind"), "__k", nothing, *_kind_arms(e, arms)),
        ),
    )


def _results(e, L, res):
    """Snippet: a write function's result spread over the node's inputs."""
    return G(e, "gen_results", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "node"), graft(e, e.v("st")), res)


def _write_array(e, L, nn, k, elem, nest_write):
    st = nn.st
    w2 = e.v("__w2")
    body_ = [
        e.let("__w2", _new_writer(e, L)),
        e.foreach(e.v("__xs"), "__x", e.seq(*nest_write(e.v("__x"), w2))),
        _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
    ]
    return e.seq(
        _port(e, "p_out", "output"),
        *elem_lets(e, L, elem),
        e.let("mode", e.fld(k, "mode")),
        e.if_only(
            e.eq(e.v("mode"), e.int_of(0)),
            e.seq(
                _port(e, "p_len", "len"),
                *_len_lets(e, L, "p_len"),
                _with_len(
                    e,
                    L,
                    [e.let("__xs", nn.val("p_out")), *body_],
                    _checked_len(e, L, nn, "p_len", e.fld(e.v("__xs"), "len")),
                ),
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
                            e.let("__xs", nn.val("p_out")),
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("__xs"), "len"), lo(e, "count"))),
                                throw(
                                    e,
                                    L,
                                    "count",
                                    e.cat(
                                        e.s("the array has "),
                                        e.to_str(e.fld(e.v("__xs"), "len")),
                                        e.s(" elements but the format requires exactly "),
                                        e.to_str(lo(e, "count")),
                                    ),
                                ),
                            ),
                            *body_,
                        ),
                    ),
                ),
            ),
        ),
        ret_code(e, S(e, e.seq(e.let("__xs", nn.val("p_out")), *body_))),
    )


def _write_enum(e, L, nn, k):
    st = nn.st
    w2 = e.v("__w2")

    def arm(tag_stmts):
        return e.seq(
            *nn.nest_write_state("init"),
            nn.assign("vrp", e.v("__pl"), True, st=e.v("__st2"), scope_var="vs"),
            e.let("__w2", _new_writer(e, L)),
            nn.run("vs", w2, True),
            _seg_slot(e, L, st, e.call_m0(w2, "bytes")),
            *tag_stmts,
        )

    lit_tag = [e.let("__tv", graft(e, e.v("lit"))), nn.assign("p_tag", e.v("__tv"), True)]
    vs_lets = lambda vs_expr: [  # noqa: E731
        e.let("vs", vs_expr),
        e.let("init", S(e, G(e, "gen_init", lo(e, "codec"), lo_key(e, "vs")))),
        e.let("vrp", ib_call(e, "root_port", e.v("vs"))),
    ]

    def link(arm_expr):
        return L.set_at(
            e.v("rest"),
            e.int_of(0),
            S(
                e,
                e.mb.match_of(nn.val("p_out"), e.s("__pl"), [(lo(e, "vname"), arm_expr)], graft(e, e.v("tail"))),
            ),
        )

    return e.seq(
        _port(e, "p_tag", "tag"),
        _port(e, "p_out", "output"),
        _ntype(e, L, "p_tag", "tt"),
        e.let("pst", e.call_m(e.v("codec"), "state", e.v("scope"))),
        e.let(
            "rest", L.new_list(e.mb.types_cve(), S(e, e.mb.panic(e.s("inarybay-dynamic: an enum value of no variant"))))
        ),
        e.foreach(
            e.fld(e.v("node"), "default"),
            "d",
            e.seq(
                *vs_lets(e.fld(e.v("d"), "element")),
                e.let("vname", e.call_m0(e.fld(e.v("d"), "variant"), "name")),
                e.let("p_dummy", ib_call(e, "port_named", e.fld(e.v("d"), "dummy"), e.s("output"))),
                e.let("tail", L.first(e.v("rest"))),
                link(arm([e.let("__tv", nn.elem_val("vs", "p_dummy")), nn.assign("p_tag", e.v("__tv"), True)])),
            ),
        ),
        e.foreach(
            e.fld(e.v("node"), "variants"),
            "vr",
            e.seq(
                e.let("vname", e.call_m0(e.fld(e.v("vr"), "variant"), "name")),
                e.let("tv", e.fld(e.v("vr"), "tag")),
                e.let("lit", _tag_literal(e, L, "tt")),
                e.let("tail", L.first(e.v("rest"))),
                e.if_else(
                    L.empty(e.fld(e.v("vr"), "element")),
                    link(e.seq(_seg_slot(e, L, st, L.new_list(L.ubyte_t())), *lit_tag)),
                    e.seq(*vs_lets(L.first(e.fld(e.v("vr"), "element"))), link(arm(lit_tag))),
                ),
            ),
        ),
        ret_code(e, L.first(e.v("rest"))),
    )


def _write_object(e, L, nn):
    return e.seq(
        _port(e, "p_out", "output"),
        e.let("codes", L.new_list(code_t(e))),
        e.foreach(
            e.fld(e.v("node"), "fields"),
            "f",
            e.seq(
                e.let("fp", e.fld(e.v("f"), "port")),
                e.let("fk", key(e, e.call_m0(e.fld(e.v("f"), "field"), "name"))),
                push_code(
                    e,
                    "codes",
                    S(
                        e,
                        e.seq(
                            e.let("__fv", e.mb.field(nn.val("p_out"), lo(e, "fk"))), nn.assign("fp", e.v("__fv"), True)
                        ),
                    ),
                ),
            ),
        ),
        ret_code(e, seq_codes(e, e.v("codes"))),
    )


def _write_int(e, L, nn, k):
    def bytes_code():
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__v", _wl(e, nn.val("p_out"))),
                    e.if_only(
                        e.not_(RT(e, "fits", e.v("__v"), e.mb.operator_mul(lo(e, "n"), e.int_of(8)), lo(e, "signed"))),
                        throw(
                            e,
                            L,
                            "range",
                            e.cat(
                                e.s("value "),
                                e.to_str(e.v("__v")),
                                e.s(" doesn't fit in "),
                                e.to_str(lo(e, "n")),
                                e.s(" bytes"),
                            ),
                        ),
                    ),
                    e.let("__b", RT(e, "zeros", lo(e, "n"))),
                    RT(e, "int_to_bytes", e.v("__b"), e.int_of(0), lo(e, "n"), lo(e, "big"), e.v("__v")),
                    nn.assign("p_in", e.v("__b"), True),
                ),
            ),
        )

    def bits_code():
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__v", _wl(e, nn.val("p_out"))),
                    e.if_only(
                        e.not_(RT(e, "fits", e.v("__v"), lo(e, "n"), lo(e, "signed"))),
                        throw(
                            e,
                            L,
                            "range",
                            e.cat(
                                e.s("value "),
                                e.to_str(e.v("__v")),
                                e.s(" doesn't fit in "),
                                e.to_str(lo(e, "n")),
                                e.s(" bits"),
                            ),
                        ),
                    ),
                    e.let("__iv", e.call_m(e.v("__v"), "wrap", lo(e, "it"))),
                    nn.assign("p_in", e.v("__iv"), True),
                ),
            ),
        )

    return e.seq(
        _port(e, "p_in", "input"),
        _port(e, "p_out", "output"),
        _ntype(e, L, "p_in", "it"),
        e.let("big", e.fld(k, "big")),
        e.let("signed", e.fld(k, "signed")),
        e.match_of(
            L.first(e.fld(ib_call(e, "net_of", e.v("p_in")), "type")),
            "__it",
            L.panic(e.s("int "), e.v("nid"), e.s(" input must be bytes or bits")),
            p("bytes", e.seq(e.let("n", e.fld(e.v("__it"), "n")), bytes_code())),
            p("bits", e.seq(e.let("n", e.fld(e.v("__it"), "n")), bits_code())),
        ),
    )


def _write_float(e, L, nn, k):
    def code(n):
        bits = _wl(e, RT(e, "float_to_bits", nn.val("p_out"))) if n == 4 else RT(e, "double_to_bits", nn.val("p_out"))
        return ret_code(
            e,
            S(
                e,
                e.seq(
                    e.let("__bits", bits),
                    e.let("__b", RT(e, "zeros", e.int_of(n))),
                    RT(e, "int_to_bytes", e.v("__b"), e.int_of(0), e.int_of(n), lo(e, "big"), e.v("__bits")),
                    nn.assign("p_in", e.v("__b"), True),
                ),
            ),
        )

    return e.seq(
        _port(e, "p_in", "bytes"),
        _port(e, "p_out", "output"),
        e.let("big", e.fld(k, "big")),
        e.match_of(
            L.first(e.fld(ib_call(e, "net_of", e.v("p_in")), "type")),
            "__it",
            L.panic(e.s("float input must be 4 or 8 bytes")),
            p("bytes", e.if_else(e.eq(e.fld(e.v("__it"), "n"), e.int_of(4)), code(4), code(8))),
        ),
    )


def stream_node(e, L, top):
    nn = N(e, L)
    io, st = nn.io, nn.st
    k = e.v("__k")
    nothing = ret_code(e, S(e, e.seq()))
    plain = ret_code(
        e,
        S(
            e,
            e.seq(
                e.let("__s", _seg_get(e, L, st)),
                e.call_m(io, "write", e.v("__s")),
                _bump(e, st, e.fld(e.v("__s"), "len")),
            ),
        ),
    )
    fixups = e.mb.field(graft(e, e.v("fst")), e.s("fixups"))
    fixup = lambda end, pos, bytes_: e.push(  # noqa: E731
        fixups,
        e.mb.as_(
            e.rec(p("end", L.true() if end else L.false()), p("pos", pos), p("bytes", bytes_)),
            up(e, e.fld(e.v("fixup_r"), "type")),
        ),
    )
    fst = e.let(
        "fst",
        L.call(
            "chain",
            e.rec(
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("from", e.v("scope")),
                p("to", ib_call(e, "stream_root", e.v("scope"))),
                p("st", e.v("st")),
            ),
        ),
    )
    region_err = throw(
        e,
        L,
        "region",
        e.cat(
            e.s("the region is "),
            e.to_str(e.fld(e.v("__s"), "len")),
            e.s(" bytes but starts only "),
            e.to_str(e.v("__pos")),
            e.s(" bytes before the end"),
        ),
    )
    arms = [
        (tag, plain)
        for tag in [
            "fixed_range",
            "dynamic_bytes",
            "delimited_bytes",
            "remaining_bytes",
            "varint",
            "array",
            "enum_",
            "option",
            "sized",
            "captured",
            "call",
            "serial_custom",
        ]
    ]
    arms += [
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
                            e.let("__pad", _pad(e, st)),
                            e.call_m(io, "write", RT(e, "zeros", e.v("__pad"))),
                            _bump(e, st, e.v("__pad")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            e.seq(
                _port(e, "p_pos", "pos"),
                fst,
                e.if_else(
                    e.fld(k, "end"),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__s", _seg_get(e, L, st)),
                                e.let("__pos", _wi(e, nn.val("p_pos"))),
                                e.if_only(e.mb.operator_gt(e.fld(e.v("__s"), "len"), e.v("__pos")), region_err),
                                fixup(True, e.v("__pos"), e.v("__s")),
                            ),
                        ),
                    ),
                    ret_code(
                        e,
                        S(
                            e,
                            e.seq(
                                e.let("__s", _seg_get(e, L, st)),
                                e.let("__pos", _wi(e, nn.val("p_pos"))),
                                fixup(False, e.v("__pos"), e.v("__s")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            e.seq(
                fst,
                e.let("maxd", e.call_m(e.fld(k, "max_distance"), "wrap", e.mb.types_int())),
                ret_code(
                    e,
                    S(
                        e,
                        e.seq(
                            e.let("__s", _seg_get(e, L, st)),
                            e.if_only(
                                e.mb.operator_gt(e.fld(e.v("__s"), "len"), lo(e, "maxd")),
                                throw(
                                    e,
                                    L,
                                    "region",
                                    e.cat(
                                        e.s("the region is "),
                                        e.to_str(e.fld(e.v("__s"), "len")),
                                        e.s(" bytes, more than the maximum scan distance"),
                                    ),
                                ),
                            ),
                            fixup(True, e.fld(e.v("__s"), "len"), e.v("__s")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        e,
        top,
        "gen_stream_node",
        body(
            e,
            *node_prelude(e, L, "gen_stream_node"),
            e.match_of(e.fld(e.v("node"), "kind"), "__k", nothing, *_kind_arms(e, arms)),
        ),
    )


def fn_args(e, L, top):
    """`gen_args((codec, scope, node, st, io, mode))`: the argument record of the node's function (see ARG_MODES):
    `{ctx, inputs, context}` and kin, `inputs`/`context` the value of a single port, a tuple of several, `()` for
    none; a procedure call's `{reader, offset, <params>}` or `{writer, value, <params>}`.
    `gen_results((codec, scope, node, st, res))`: a write function's result stored to the node's inputs (one value,
    or a tuple stored in the node's result slot first, each input then taking its element)."""
    ck = e.mb.types_constkey()
    st_v = e.v("st")

    def put(name, cv):
        return e.call_m(e.v("rf"), "put", e.tup(key(e, e.s(name)), e.eresult_ok(e.mb.types_cve(), cv)))

    ctx = lambda writing: S(e, ctx_value(e, L, graft(e, st_v), writing))  # noqa: E731
    io = graft(e, e.v("io"))
    ins = tuple_cv(e, L, ib_call(e, "inputs_of", e.v("node")), st_v)
    ctxs = tuple_cv(e, L, ib_call(e, "contexts_of", e.v("node")), st_v)

    def mode(m, *stmts):
        return e.if_only(e.eq(e.v("mode"), e.int_of(ARG_MODES[m])), e.seq(*stmts))

    rv = cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("record_value"), e.v("rf")))
    params = (
        e.let(
            "proc",
            e.match_of(
                e.fld(e.v("node"), "kind"),
                "__ck",
                L.panic(e.s("not a call node")),
                p("call", e.fld(e.v("__ck"), "procedure")),
            ),
        ),
        e.foreach(
            e.fld(e.v("proc"), "params"),
            "pp",
            e.seq(
                e.let("cp", ib_call(e, "port_named", e.v("node"), e.fld(e.v("pp"), "name"))),
                e.call_m(
                    e.v("rf"),
                    "put",
                    e.tup(
                        key(e, e.fld(e.v("pp"), "name")),
                        e.eresult_ok(
                            e.mb.types_cve(),
                            S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "cp"), graft(e, st_v))),
                        ),
                    ),
                ),
            ),
        ),
    )
    p_out_val = S(e, G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "p_out"), graft(e, st_v)))
    cf_impl(
        e,
        top,
        "gen_args",
        body(
            e,
            *args(
                e,
                "gen_args",
                [
                    ("codec", codec_spec(e)),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("st", None),
                    ("io", None),
                    ("mode", "int"),
                ],
            ),
            e.let("nid", e.fld(e.v("node"), "id")),
            e.let("rf", e.map_new(ck, e.call(e.mb.types_eresult(), e.mb.types_cve()))),
            # a procedure's argument record is cast to its function's argument type
            mode(
                "call_read",
                put("reader", S(e, io)),
                put("offset", S(e, _offset(e, graft(e, st_v)))),
                *params,
                ret_code(
                    e,
                    unwrap_cve_m(
                        e,
                        cast_value(e, xx(e), loc(e), L.call("proc_args_type", e.v("codec"), e.v("proc"), L.true()), rv),
                    ),
                ),
            ),
            mode(
                "call_write",
                put("writer", S(e, io)),
                e.let("p_out", ib_call(e, "port_named", e.v("node"), e.s("output"))),
                put("value", p_out_val),
                *params,
                ret_code(
                    e,
                    unwrap_cve_m(
                        e,
                        cast_value(
                            e, xx(e), loc(e), L.call("proc_args_type", e.v("codec"), e.v("proc"), L.false()), rv
                        ),
                    ),
                ),
            ),
            mode(
                "serial_read", put("ctx", ctx(False)), put("reader", S(e, io)), put("inputs", ins), put("context", ctxs)
            ),
            mode(
                "serial_write",
                put("ctx", ctx(True)),
                put("writer", S(e, io)),
                e.let("p_out", ib_call(e, "port_named", e.v("node"), e.s("output"))),
                put("value", p_out_val),
                put("context", ctxs),
            ),
            mode("custom_read", put("ctx", ctx(False)), put("inputs", ins), put("context", ctxs)),
            mode(
                "custom_write",
                put("ctx", ctx(True)),
                e.let("p_out", ib_call(e, "port_named", e.v("node"), e.s("output"))),
                put("value", p_out_val),
                put("context", ctxs),
            ),
            mode("derive", put("ctx", ctx(False)), put("context", ctxs)),
            mode("check", put("ctx", ctx(False)), put("inputs", ctxs)),
            mode("computed_check", put("ctx", ctx(False)), put("inputs", ins), put("context", ctxs)),
            mode("computed_compute", put("ctx", ctx(True)), put("context", ctxs)),
            ret_code(e, rv),
        ),
    )
    res = graft(e, e.v("res"))
    st = graft(e, st_v)
    cf_impl(
        e,
        top,
        "gen_results",
        body(
            e,
            *args(
                e,
                "gen_results",
                [("codec", codec_spec(e)), ("scope", "scope"), ("node", "node"), ("st", None), ("res", None)],
            ),
            e.let("ins", ib_call(e, "inputs_of", e.v("node"))),
            e.if_only(
                e.eq(L.length(e.v("ins")), e.int_of(1)),
                e.seq(
                    e.let("p0", L.first(e.v("ins"))),
                    ret_code(
                        e,
                        S(
                            e,
                            G(e, "gen_assign", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "p0"), st, res, e.b(True)),
                        ),
                    ),
                ),
            ),
            e.let("rk", L.call("slot_key", e.s("r"), e.fld(e.v("node"), "uid"))),
            e.let("rt", e.call_m(e.v("codec"), "slot_type", e.tup(e.v("scope"), e.v("rk")))),
            e.let("codes", L.new_list(code_t(e))),
            push_code(
                e,
                "codes",
                S(e, cell_set(e, st, lo(e, "rk"), res)),
            ),
            e.let("i", e.int_of(0)),
            e.foreach(
                e.v("ins"),
                "pi",
                e.seq(
                    e.let("ik", e.call(e.eval_builtin("constkey_int"), e.call_m(e.v("i"), "wrap", e.mb.types_long()))),
                    push_code(
                        e,
                        "codes",
                        S(
                            e,
                            e.seq(
                                e.let(
                                    "__r",
                                    e.mb.field(cell_get(e, st, lo(e, "rk")), lo(e, "ik")),
                                ),
                                G(
                                    e,
                                    "gen_assign",
                                    lo(e, "codec"),
                                    lo_key(e, "scope"),
                                    lo_key(e, "pi"),
                                    st,
                                    e.v("__r"),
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
