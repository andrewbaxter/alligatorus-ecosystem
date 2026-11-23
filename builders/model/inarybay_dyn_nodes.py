"""inarybay-dynamic.atz, part four: each node's code: `gen_read_node`, `gen_write_node` (the value phase),
`gen_stream_node` (the stream phase), all `((codec, scope, node, io, st))`; `gen_args` and `gen_results` compose a
target function's argument record and spread its result over a node's inputs. See inarybay_dynamic.py."""

from ..eco_mb import entry
from ..target_mb import body, cast_value, code_type, graft, loc, record_target, unwrap_code_value_method, xx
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
from .inarybay_dyn_gen import RT, cell_get, cell_set, codec_spec, throw
from .gen import by_constv, cf_impl
from .iby_snip import G, S, args, ib_call, key, lo, lo_key, object_read, push_code, ret_code, seq_codes, up, with_len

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


def _kind_arms(builder, names_bodies):
    return [entry(tag, b) for tag, b in names_bodies]


def _port(builder, var, name):
    return builder.let(var, ib_call(builder, "port_named", builder.use("node"), builder.string(name)))


def _ntype(builder, L, port_var, bind):
    return builder.let(
        bind, L.call("net_type", builder.use("codec"), ib_call(builder, "net_of", builder.use(port_var)))
    )


def _make(builder, payload):
    """In a snippet: the union value of the variant `vh` over `payload` (themodel-dynamic's `make`)."""
    return builder.call(
        up(builder, builder.field(builder.use("tmd"), "make")),
        builder.tuple(lo(builder, "g"), lo(builder, "vh"), payload),
    )


def _cond_expr(builder, kind, value):
    """In a snippet: `value` equals the constant `tvv` (lowered) of the constv kind `kind`."""
    if kind == "int":
        return builder.equal(_wl(builder, value), lo(builder, "tvv"))
    if kind == "bytes":
        return RT(builder, "bytes_eq", value, lo(builder, "tvv"))
    return builder.equal(value, lo(builder, "tvv"))


def _tag_cond(builder, L, tag_val):
    """Host: the cve of the condition that the tag value (a self-contained snippet expression) equals the variant's
    tag (`tv` bound, a constv)."""
    return by_constv(builder, builder.use("tv"), lambda kind: S(builder, _cond_expr(builder, kind, tag_val)), L.block)


def _tag_literal(builder, L, type_var):
    """Host: the cve of the constant `tv` (a constv) as a value of the type bound as `type_var`."""
    lits = {
        "int": lambda: S(builder, builder.module_builder.as_(lo(builder, "tvv"), lo(builder, type_var))),
        "bool": lambda: S(builder, lo(builder, "tvv")),
        "str": lambda: S(
            builder, builder.module_builder.as_(lo(builder, "tvv"), builder.module_builder.types_string())
        ),
        "bytes": lambda: S(builder, lo(builder, "tvv")),
    }
    return by_constv(builder, builder.use("tv"), lambda kind: lits[kind](), L.block)


def _checked_len(builder, L, nn, port_var, n_expr):
    """Snippet statements assigning the length `n_expr` (an int) to the length port, a range error when it does not
    fit the port's integer (host lets `lsigned`, `lbits`, `lt` bound by `_len_lets`)."""
    return [
        builder.let("__n", _wl(builder, n_expr)),
        builder.if_only(
            builder.not_(RT(builder, "fits", builder.use("__n"), lo(builder, "lbits"), lo(builder, "lsigned"))),
            throw(builder, L, "range", [("value", builder.use("__n")), ("bits", lo(builder, "lbits"))]),
        ),
        builder.let("__lv", builder.call_method(builder.use("__n"), "wrap", lo(builder, "lt"))),
        nn.assign(port_var, builder.use("__lv"), True),
    ]


def _len_lets(builder, L, port_var):
    """Host lets for a length port: its assignment `lmode`, its int's `lsigned`, `lbits` and type `lt`."""
    return [
        builder.let("lmode", ib_call(builder, "assign_mode", builder.use(port_var), L.true())),
        _ntype(builder, L, port_var, "lt"),
        builder.let(
            "__lr",
            builder.call_method_no_argument(
                ib_call(
                    builder,
                    "ptype_ref",
                    L.first(builder.field(ib_call(builder, "net_of", builder.use(port_var)), "type")),
                ),
                "view",
            ),
        ),
        builder.let(
            "lsigned",
            builder.match_of(
                builder.use("__lr"),
                "__li",
                L.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__li"), "signed")),
            ),
        ),
        builder.let(
            "lbits",
            builder.match_of(
                builder.use("__lr"),
                "__li",
                L.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__li"), "bits")),
            ),
        ),
    ]


def _fn_call(builder, L, fn_field, mode, io_expr=None, result=True):
    """Snippet: the node's function `fn_field` (of the kind payload, a host-lowered value bound as `fn_<field>`)
    called with the argument record of `mode`."""
    io = graft(builder, builder.use("io")) if io_expr is None else io_expr
    call = builder.call(
        lo(builder, "fn_" + fn_field),
        G(
            builder,
            "gen_args",
            lo(builder, "codec"),
            lo_key(builder, "scope"),
            lo_key(builder, "node"),
            graft(builder, builder.use("st")),
            io,
            builder.number(ARG_MODES[mode]),
        ),
    )
    return call


def read_node(builder, L, top):
    nn = N(builder, L)
    io, st = nn.io, nn.st
    k = builder.use("__k")
    nothing = ret_code(builder, S(builder, builder.sequence()))
    elem = first_elem(builder)

    def nest_read(io_expr, offset=None):
        return [*nn.nest_state("elem", "init", offset), nn.run("elem", io_expr, False)]

    arms = [
        (
            "fixed_range",
            builder.sequence(
                builder.let("len", builder.field(k, "len")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__b", _read_n(builder, L, io, lo(builder, "len"), st)),
                            _seg_slot(builder, L, st, builder.use("__b")),
                            _bump(builder, st, lo(builder, "len")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(k, "alignment")),
                builder.let("sh", builder.field(k, "shift")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, st)),
                            builder.if_only(
                                builder.module_builder.operator_gt(builder.use("__pad"), builder.int_of(0)),
                                builder.sequence(
                                    builder.let("__x", _read_n(builder, L, io, builder.use("__pad"), st)),
                                    _bump(builder, st, builder.use("__pad")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__n", _wi(builder, nn.val("p_len"))),
                            builder.let("__v", _read_n(builder, L, io, builder.use("__n"), st)),
                            _bump(builder, st, builder.use("__n")),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                builder.let("delim", builder.field(k, "delimiter")),
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.match_of(
                                    builder.call_method(io, "read_delimited", lo(builder, "delim")),
                                    "__rb",
                                    None,
                                    entry("some", builder.use("__rb")),
                                    entry(
                                        "none",
                                        throw(builder, L, "unterminated", (), _offset(builder, st)),
                                    ),
                                ),
                            ),
                            _bump(
                                builder,
                                st,
                                builder.module_builder.operator_add(
                                    builder.field(builder.use("__v"), "len"), builder.field(lo(builder, "delim"), "len")
                                ),
                            ),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__v", builder.call_method(io, "read_all", builder.tuple())),
                            _bump(builder, st, builder.field(builder.use("__v"), "len")),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
                _ntype(builder, L, "p_out", "ot"),
                builder.let("zig", builder.field(k, "zigzag")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__r", RT(builder, "varint_read", io)),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__r"), "status"), builder.int_of(1)),
                                throw(builder, L, "eof", [("needed", builder.int_of(1))], _offset(builder, st)),
                            ),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__r"), "status"), builder.int_of(2)),
                                throw(builder, L, "varint", (), _offset(builder, st)),
                            ),
                            _bump(builder, st, builder.field(builder.use("__r"), "len")),
                            builder.let(
                                "__v",
                                builder.call_method(
                                    builder.if_else(
                                        lo(builder, "zig"),
                                        RT(builder, "zigzag_decode", builder.field(builder.use("__r"), "value")),
                                        builder.field(builder.use("__r"), "value"),
                                    ),
                                    "wrap",
                                    lo(builder, "ot"),
                                ),
                            ),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("array", _read_array(builder, L, nn, k, elem, nest_read)),
        ("enum_", _read_enum(builder, L, nn, k)),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                _ntype(builder, L, "rp", "et"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.if_else(
                            nn.val("p_present"),
                            builder.sequence(
                                *nest_read(io),
                                builder.module_builder.set(
                                    _offset(builder, st), _offset(builder, builder.use("__st2"))
                                ),
                                builder.let("__x", nn.elem_val("elem", "rp")),
                                builder.let(
                                    "__v",
                                    builder.call_method(
                                        builder.call(builder.module_builder.types_option(), lo(builder, "et")),
                                        "some",
                                        builder.use("__x"),
                                    ),
                                ),
                                nn.assign("p_out", builder.use("__v"), False),
                            ),
                            builder.sequence(
                                builder.let(
                                    "__v",
                                    builder.call_method(
                                        builder.call(builder.module_builder.types_option(), lo(builder, "et")),
                                        "none",
                                        builder.tuple(),
                                    ),
                                ),
                                nn.assign("p_out", builder.use("__v"), False),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("sized", _read_sized(builder, L, nn, elem, nest_read)),
        (
            "captured",
            builder.sequence(
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__start", builder.call_method_no_argument(io, "pos")),
                            *nest_read(io),
                            builder.module_builder.set(_offset(builder, st), _offset(builder, builder.use("__st2"))),
                            builder.let(
                                "__cb",
                                RT(
                                    builder,
                                    "sublist",
                                    builder.call_method_no_argument(io, "data"),
                                    builder.use("__start"),
                                    builder.module_builder.operator_sub(
                                        builder.call_method_no_argument(io, "pos"), builder.use("__start")
                                    ),
                                ),
                            ),
                            nn.assign("p_bytes", builder.use("__cb"), False),
                            builder.let("__x", nn.elem_val("elem", "rp")),
                            nn.assign("p_out", builder.use("__x"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("at", _read_at(builder, L, nn, k, elem, nest_read)),
        ("scan_back", _read_scan(builder, L, nn, k, elem)),
        (
            "call",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let(
                    "fn_read", builder.call_method(builder.use("codec"), "pread", builder.field(k, "procedure"))
                ),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__res", _fn_call(builder, L, "read", "call_read")),
                            builder.module_builder.set(
                                _offset(builder, st), builder.field(builder.use("__res"), "offset")
                            ),
                            builder.let("__v", builder.field(builder.use("__res"), "value")),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_read", builder.field(k, "read")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__before", builder.call_method_no_argument(io, "pos")),
                            builder.let("__v", _fn_call(builder, L, "read", "serial_read")),
                            _bump(
                                builder,
                                st,
                                builder.module_builder.operator_sub(
                                    builder.call_method_no_argument(io, "pos"), builder.use("__before")
                                ),
                            ),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_read", builder.field(k, "read")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__v", _fn_call(builder, L, "read", "custom_read")),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_code", builder.field(k, "code")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__v", _fn_call(builder, L, "code", "derive")),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                builder.let("fn_code", builder.field(k, "code")),
                ret_code(builder, S(builder, _fn_call(builder, L, "code", "check"))),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("fn_check", builder.field(k, "check")),
                ret_code(builder, S(builder, _fn_call(builder, L, "check", "computed_check"))),
            ),
        ),
        (
            "assert_eq",
            builder.sequence(
                _port(builder, "p_a", "a"),
                _port(builder, "p_b", "b"),
                builder.let("netk", key(builder, builder.field(ib_call(builder, "net_of", builder.use("p_a")), "uid"))),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__a", nn.val("p_a")),
                            builder.let("__b", nn.val("p_b")),
                            builder.if_only(
                                builder.not_(
                                    G(
                                        builder,
                                        "gen_eq",
                                        lo(builder, "codec"),
                                        lo(builder, "netk"),
                                        builder.use("__a"),
                                        builder.use("__b"),
                                    )
                                ),
                                throw(builder, L, "mismatch", (), _offset(builder, st)),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "p_in", "input"),
                builder.let("tv", builder.field(k, "value")),
                by_constv(
                    builder,
                    builder.use("tv"),
                    lambda kind: ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                builder.let("__cv", nn.val("p_in")),
                                builder.if_only(
                                    builder.not_(_cond_expr(builder, kind, builder.use("__cv"))),
                                    throw(builder, L, "magic", (), _offset(builder, st)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _read_object(builder, L, nn, k)),
        ("int", _read_int(builder, L, nn, k)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v", builder.not_(builder.equal(_wl(builder, nn.val("p_in")), _l(builder, 0)))
                            ),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _read_float(builder, L, nn, k)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.match_of(
                                    RT(builder, "text", nn.val("p_in")),
                                    "__tx",
                                    None,
                                    entry("some", builder.use("__tx")),
                                    entry("none", throw(builder, L, "utf8", (), _offset(builder, st))),
                                ),
                            ),
                            nn.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_read_node",
        body(
            builder,
            *node_prelude(builder, L, "gen_read_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def _pad(builder, st):
    """In a snippet: the padding to the alignment (`al`, `sh` bound) from the scope's start."""
    rel = builder.module_builder.operator_sub(
        _offset(builder, st), builder.module_builder.field(st, builder.string("start"))
    )
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            lo(builder, "al"),
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(rel, lo(builder, "sh")), lo(builder, "al")
            ),
        ),
        lo(builder, "al"),
    )


def _read_array(builder, L, nn, k, elem, nest_read):
    io, st = nn.io, nn.st
    step = [
        *nest_read(io),
        builder.module_builder.set(_offset(builder, st), _offset(builder, builder.use("__st2"))),
        builder.push(builder.use("__out"), nn.elem_val("elem", "rp")),
    ]
    finish = [builder.let("__v", builder.use("__out")), nn.assign("p_out", builder.use("__v"), False)]
    start = builder.let(
        "__out",
        builder.call_method(
            builder.call(builder.module_builder.types_list(), lo(builder, "et")), "new", builder.tuple()
        ),
    )

    def code(*loop):
        return ret_code(builder, S(builder, builder.sequence(start, *loop, *finish)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *elem_lets(builder, L, elem),
        _ntype(builder, L, "rp", "et"),
        builder.let("mode", builder.field(k, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                code(
                    builder.let("__n", _wi(builder, nn.val("p_len"))),
                    L.for_range("__l", "__i", builder.use("__n"), *step),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(k, "count")),
                code(L.for_range("__l", "__i", lo(builder, "count"), *step)),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(2)),
            code(L.while_("__l", builder.not_(builder.call_method_no_argument(io, "at_eof")), *step)),
        ),
        # until: the element scope's stop predicate, read after each element (that element included)
        builder.let(
            "p_stop",
            ib_call(
                builder, "port_named", L.first(builder.field(builder.use("elem"), "nodes")), builder.string("stop")
            ),
        ),
        code(
            L.while_(
                "__l",
                L.true(),
                *step,
                builder.let("__stop", nn.elem_val("elem", "p_stop")),
                builder.if_only(builder.use("__stop"), builder.module_builder.return_label("__l")),
            )
        ),
    )


def _read_enum(builder, L, nn, k):
    io, st = nn.io, nn.st

    def arm(with_dummy):
        stmts = [builder.let("__tag", nn.val("p_tag")), *nn.nest_state("vs", "init")]
        if with_dummy:
            stmts.append(nn.assign("p_dummy", builder.use("__tag"), False, st=builder.use("__st2"), scope_var="vs"))
        stmts += [
            nn.run("vs", io, False),
            builder.module_builder.set(_offset(builder, st), _offset(builder, builder.use("__st2"))),
            builder.let("__pl", nn.elem_val("vs", "vrp")),
            builder.let("__u", _make(builder, builder.use("__pl"))),
            nn.assign("p_out", builder.use("__u"), False),
        ]
        return builder.sequence(*stmts)

    unit_arm = builder.sequence(
        builder.let("__u", _make(builder, builder.tuple())), nn.assign("p_out", builder.use("__u"), False)
    )
    vs_lets = lambda vs_expr: [  # noqa: E731
        builder.let("vs", vs_expr),
        builder.let("init", S(builder, G(builder, "gen_init", lo(builder, "codec"), lo_key(builder, "vs")))),
        builder.let("vrp", ib_call(builder, "root_port", builder.use("vs"))),
    ]
    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let("rest", L.new_list(builder.module_builder.types_code_value())),
        builder.if_else(
            L.nonempty(builder.field(builder.use("node"), "default")),
            builder.sequence(
                builder.let("d", L.first(builder.field(builder.use("node"), "default"))),
                *vs_lets(builder.field(builder.use("d"), "element")),
                builder.let("vh", builder.field(builder.use("d"), "variant")),
                builder.let(
                    "p_dummy",
                    ib_call(builder, "port_named", builder.field(builder.use("d"), "dummy"), builder.string("output")),
                ),
                builder.push(builder.use("rest"), S(builder, arm(True))),
            ),
            builder.push(
                builder.use("rest"),
                S(
                    builder,
                    builder.sequence(
                        builder.let("__tag", nn.val("p_tag")), throw(builder, L, "tag", (), _offset(builder, st))
                    ),
                ),
            ),
        ),
        # the variants checked in order (the chain is built from the last)
        builder.let("vars", builder.field(builder.use("node"), "variants")),
        builder.let("vi", builder.module_builder.operator_sub(L.length(builder.use("vars")), builder.int_of(1))),
        L.while_(
            "__vl",
            builder.module_builder.operator_ge(builder.use("vi"), builder.int_of(0)),
            builder.let("vr", L.get(builder.use("vars"), builder.use("vi"))),
            builder.let("vh", builder.field(builder.use("vr"), "variant")),
            builder.let("tv", builder.field(builder.use("vr"), "tag")),
            builder.let("cond", _tag_cond(builder, L, nn.val("p_tag"))),
            builder.let("tail", L.first(builder.use("rest"))),
            builder.if_else(
                L.empty(builder.field(builder.use("vr"), "element")),
                L.set_at(
                    builder.use("rest"),
                    builder.int_of(0),
                    S(
                        builder,
                        builder.if_else(
                            graft(builder, builder.use("cond")), unit_arm, graft(builder, builder.use("tail"))
                        ),
                    ),
                ),
                builder.sequence(
                    *vs_lets(L.first(builder.field(builder.use("vr"), "element"))),
                    L.set_at(
                        builder.use("rest"),
                        builder.int_of(0),
                        S(
                            builder,
                            builder.if_else(
                                graft(builder, builder.use("cond")), arm(False), graft(builder, builder.use("tail"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.use("vi"), builder.module_builder.operator_sub(builder.use("vi"), builder.int_of(1))
            ),
        ),
        ret_code(builder, L.first(builder.use("rest"))),
    )


def _read_sized(builder, L, nn, elem, nest_read):
    io, st = nn.io, nn.st

    def code(consumed):
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let("__n", _wi(builder, nn.val("p_len"))),
                    builder.let("__b", _read_n(builder, L, io, builder.use("__n"), st)),
                    builder.let("__r2", _new_reader(builder, builder.use("__b"))),
                    *nest_read(builder.use("__r2")),
                    builder.let("__c", consumed),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("__c"), builder.use("__n"))),
                        throw(
                            builder,
                            L,
                            "unconsumed",
                            [("consumed", builder.use("__c")), ("len", builder.use("__n"))],
                            _offset(builder, st),
                        ),
                    ),
                    builder.module_builder.set(_offset(builder, st), _offset(builder, builder.use("__st2"))),
                    builder.let("__x", nn.elem_val("elem", "rp")),
                    nn.assign("p_out", builder.use("__x"), False),
                ),
            ),
        )

    r2 = builder.use("__r2")
    return builder.sequence(
        _port(builder, "p_len", "len"),
        _port(builder, "p_out", "output"),
        *elem_lets(builder, L, elem),
        builder.if_else(
            ib_call(builder, "seeks_from_end", builder.use("elem")),
            code(
                builder.module_builder.operator_add(
                    builder.call_method_no_argument(r2, "pos"), builder.call_method_no_argument(r2, "end_tail")
                )
            ),
            code(builder.call_method_no_argument(r2, "pos")),
        ),
    )


def _read_at(builder, L, nn, k, elem, nest_read):
    io, st = nn.io, nn.st

    def code(end, iso):
        stmts = [
            builder.let("__p0", _wi(builder, nn.val("p_pos"))),
            builder.let("__saved", builder.call_method_no_argument(io, "pos")),
        ]
        if end:
            if iso:
                stmts.append(builder.call_method(io, "tail_at_least", builder.use("__p0")))
            stmts += [
                builder.let(
                    "__p",
                    builder.module_builder.operator_sub(
                        builder.call_method_no_argument(io, "len"), builder.use("__p0")
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__p"), builder.int_of(0)),
                    throw(builder, L, "before_start", [("distance", builder.use("__p0"))], _offset(builder, st)),
                ),
            ]
        else:
            stmts.append(builder.let("__p", builder.use("__p0")))
        stmts += [
            builder.call_method(io, "seek", builder.use("__p")),
            *nest_read(io, builder.use("__p")),
            builder.call_method(io, "seek", builder.use("__saved")),
            builder.let("__x", nn.elem_val("elem", "rp")),
            nn.assign("p_out", builder.use("__x"), False),
        ]
        return ret_code(builder, S(builder, builder.sequence(*stmts)))

    return builder.sequence(
        _port(builder, "p_pos", "pos"),
        _port(builder, "p_out", "output"),
        *elem_lets(builder, L, elem),
        builder.let("iso", ib_call(builder, "is_isolated", ib_call(builder, "stream_root", builder.use("scope")))),
        builder.if_else(
            builder.field(k, "end"),
            builder.if_else(builder.use("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _read_scan(builder, L, nn, k, elem):
    io, st = nn.io, nn.st
    err_t = up(builder, builder.field(builder.use("err_r"), "type"))

    def code(iso):
        siglen = builder.field(lo(builder, "sig"), "len")
        stmts = [
            builder.let("__saved", builder.call_method_no_argument(io, "pos")),
            builder.let("__len", builder.call_method_no_argument(io, "len")),
            builder.let(
                "__start",
                builder.if_else(
                    builder.module_builder.operator_gt(builder.use("__len"), lo(builder, "maxd")),
                    builder.module_builder.operator_sub(builder.use("__len"), lo(builder, "maxd")),
                    builder.int_of(0),
                ),
            ),
            builder.let(
                "__win",
                RT(
                    builder,
                    "sublist",
                    builder.call_method_no_argument(io, "data"),
                    builder.use("__start"),
                    builder.module_builder.operator_sub(builder.use("__len"), builder.use("__start")),
                ),
            ),
            builder.let("__found", builder.record(entry("v", builder.int_of(-1)))),
            builder.let(
                "__next",
                builder.record(
                    entry(
                        "v",
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_sub(builder.field(builder.use("__win"), "len"), siglen),
                            builder.int_of(1),
                        ),
                    )
                ),
            ),
            builder.let(
                "__val",
                builder.record(
                    entry(
                        "v",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), lo(builder, "et")),
                            "none",
                            builder.tuple(),
                        ),
                    )
                ),
            ),
            L.while_(
                "__scan",
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "v"), builder.int_of(0)),
                builder.let(
                    "__i",
                    RT(
                        builder,
                        "find_back",
                        builder.use("__win"),
                        lo(builder, "sig"),
                        builder.field(builder.use("__next"), "v"),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__i"), builder.int_of(0)),
                    builder.module_builder.return_label("__scan"),
                ),
                builder.module_builder.set(builder.field(builder.use("__next"), "v"), builder.use("__i")),
                builder.let("__at", builder.module_builder.operator_add(builder.use("__i"), siglen)),
                builder.let(
                    "__r2",
                    _new_reader(
                        builder,
                        RT(
                            builder,
                            "sublist",
                            builder.use("__win"),
                            builder.use("__at"),
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("__win"), "len"), builder.use("__at")
                            ),
                        ),
                    ),
                ),
                *nn.nest_state(
                    "elem", "init", builder.module_builder.operator_add(builder.use("__start"), builder.use("__at"))
                ),
                # a candidate that fails to parse (or leaves bytes after the region) is passed over
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        nn.run("elem", builder.use("__r2"), False),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.call_method_no_argument(builder.use("__r2"), "pos"),
                                    builder.call_method_no_argument(builder.use("__r2"), "len"),
                                )
                            ),
                            throw(
                                builder,
                                L,
                                "unconsumed",
                                [
                                    ("consumed", builder.call_method_no_argument(builder.use("__r2"), "pos")),
                                    ("len", builder.call_method_no_argument(builder.use("__r2"), "len")),
                                ],
                                _offset(builder, builder.use("__st2")),
                            ),
                        ),
                        builder.let("__x", nn.elem_val("elem", "rp")),
                        builder.module_builder.set(
                            builder.field(builder.use("__val"), "v"),
                            builder.call_method(
                                builder.call(builder.module_builder.types_option(), lo(builder, "et")),
                                "some",
                                builder.use("__x"),
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("__found"), "v"), builder.use("__i")),
                    ),
                    ("__e", err_t, builder.sequence()),
                    None,
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "v"), builder.int_of(0)),
                throw(builder, L, "not_found", (), _offset(builder, st)),
            ),
        ]
        if iso:
            stmts.append(
                builder.call_method(
                    io,
                    "tail_at_least",
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_sub(builder.use("__len"), builder.use("__start")),
                        builder.field(builder.use("__found"), "v"),
                    ),
                )
            )
        stmts += [
            builder.call_method(io, "seek", builder.use("__saved")),
            builder.let(
                "__y",
                builder.match_of(
                    builder.field(builder.use("__val"), "v"),
                    "__yv",
                    None,
                    entry("some", builder.use("__yv")),
                    entry(
                        "none", builder.module_builder.panic(builder.string("inarybay-dynamic: scan without a value"))
                    ),
                ),
            ),
            nn.assign("p_out", builder.use("__y"), False),
        ]
        return ret_code(builder, S(builder, builder.sequence(*stmts)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *elem_lets(builder, L, elem),
        _ntype(builder, L, "rp", "et"),
        builder.let("sig", builder.field(k, "signature")),
        builder.let(
            "maxd", builder.call_method(builder.field(k, "max_distance"), "wrap", builder.module_builder.types_int())
        ),
        builder.if_else(
            ib_call(builder, "is_isolated", ib_call(builder, "stream_root", builder.use("scope"))),
            code(True),
            code(False),
        ),
    )


def _read_object(builder, L, nn, k):
    return object_read(
        builder,
        builder.use("g"),
        builder.field(k, "type"),
        lambda: S(builder, nn.val("fp")),
        lambda v: nn.assign("p_out", v, False),
        None,
    )


def _read_int(builder, L, nn, k):
    def bytes_code():
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let(
                        "__v",
                        builder.call_method(
                            RT(
                                builder,
                                "int_from_bytes",
                                nn.val("p_in"),
                                builder.int_of(0),
                                lo(builder, "n"),
                                lo(builder, "big"),
                                lo(builder, "signed"),
                            ),
                            "wrap",
                            lo(builder, "ot"),
                        ),
                    ),
                    nn.assign("p_out", builder.use("__v"), False),
                ),
            ),
        )

    def bits_code(signed):
        raw = builder.use("__raw")
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let("__raw", _wl(builder, nn.val("p_in"))),
                    builder.let(
                        "__v",
                        builder.call_method(
                            RT(builder, "sign_extend", raw, lo(builder, "n")) if signed else raw,
                            "wrap",
                            lo(builder, "ot"),
                        ),
                    ),
                    nn.assign("p_out", builder.use("__v"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        _ntype(builder, L, "p_out", "ot"),
        builder.let("big", builder.field(k, "big")),
        builder.let("signed", builder.field(k, "signed")),
        builder.match_of(
            L.first(builder.field(ib_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            L.panic(builder.string("int "), builder.use("nid"), builder.string(" input must be bytes or bits")),
            entry("bytes", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bytes_code())),
            entry(
                "bits",
                builder.sequence(
                    builder.let("n", builder.field(builder.use("__it"), "n")),
                    builder.if_else(builder.use("signed"), bits_code(True), bits_code(False)),
                ),
            ),
        ),
    )


def _read_float(builder, L, nn, k):
    def code(n):
        raw = RT(
            builder,
            "int_from_bytes",
            nn.val("p_in"),
            builder.int_of(0),
            builder.int_of(n),
            lo(builder, "big"),
            L.false(),
        )
        value = RT(builder, "float_from_bits", _wi(builder, raw)) if n == 4 else RT(builder, "double_from_bits", raw)
        return ret_code(
            builder,
            S(builder, builder.sequence(builder.let("__v", value), nn.assign("p_out", builder.use("__v"), False))),
        )

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(k, "big")),
        builder.match_of(
            L.first(builder.field(ib_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            L.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__it"), "n"), builder.int_of(4)), code(4), code(8)
                ),
            ),
        ),
    )


def write_node(builder, L, top):
    nn = N(builder, L)
    st = nn.st
    k = builder.use("__k")
    nothing = ret_code(builder, S(builder, builder.sequence()))
    elem = first_elem(builder)
    empty = L.new_list(L.ubyte_t())

    def nest_write(payload, w):
        """Snippet statements: the element scope run into `w` with its root taking `payload`."""
        return [
            *nn.nest_write_state("init"),
            nn.assign("rp", payload, True, st=builder.use("__st2"), scope_var="elem"),
            nn.run("elem", w, True),
        ]

    w2 = builder.use("__w2")
    new_w = builder.let("__w2", _new_writer(builder, L))
    arms = [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_len_lets(builder, L, "p_len"),
                with_len(
                    builder,
                    [builder.let("__b", nn.val("p_out")), _seg_slot(builder, L, st, builder.use("__b"))],
                    _checked_len(builder, L, nn, "p_len", builder.field(builder.use("__b"), "len")),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("delim", builder.field(k, "delimiter")),
                ret_code(
                    builder,
                    S(builder, _seg_slot(builder, L, st, RT(builder, "concat", nn.val("p_out"), lo(builder, "delim")))),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                ret_code(builder, S(builder, _seg_slot(builder, L, st, nn.val("p_out")))),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.if_else(
                    builder.field(k, "zigzag"),
                    ret_code(
                        builder,
                        S(
                            builder,
                            _seg_slot(
                                builder,
                                L,
                                st,
                                RT(
                                    builder, "varint_bytes", RT(builder, "zigzag_encode", _wl(builder, nn.val("p_out")))
                                ),
                            ),
                        ),
                    ),
                    ret_code(
                        builder,
                        S(
                            builder,
                            _seg_slot(builder, L, st, RT(builder, "varint_bytes", _wl(builder, nn.val("p_out")))),
                        ),
                    ),
                ),
            ),
        ),
        ("array", _write_array(builder, L, nn, k, elem, nest_write)),
        ("enum_", _write_enum(builder, L, nn, k)),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.match_of(
                            nn.val("p_out"),
                            "__x",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    new_w,
                                    *nest_write(builder.use("__x"), w2),
                                    _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
                                    builder.let("__t", L.true()),
                                    nn.assign("p_present", builder.use("__t"), True),
                                ),
                            ),
                            entry(
                                "none",
                                builder.sequence(
                                    _seg_slot(builder, L, st, empty),
                                    builder.let("__f", L.false()),
                                    nn.assign("p_present", builder.use("__f"), True),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "sized",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                *_len_lets(builder, L, "p_len"),
                with_len(
                    builder,
                    [
                        builder.let("__x", nn.val("p_out")),
                        new_w,
                        *nest_write(builder.use("__x"), w2),
                        builder.let("__b", builder.call_method_no_argument(w2, "bytes")),
                        _seg_slot(builder, L, st, builder.use("__b")),
                    ],
                    _checked_len(builder, L, nn, "p_len", builder.field(builder.use("__b"), "len")),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(builder.use("__x"), w2),
                            builder.let("__b", builder.call_method_no_argument(w2, "bytes")),
                            _seg_slot(builder, L, st, builder.use("__b")),
                            nn.assign("p_bytes", builder.use("__b"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(builder.use("__x"), w2),
                            _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *elem_lets(builder, L, elem),
                builder.let("sig", builder.field(k, "signature")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__x", nn.val("p_out")),
                            new_w,
                            *nest_write(builder.use("__x"), w2),
                            _seg_slot(
                                builder,
                                L,
                                st,
                                RT(builder, "concat", lo(builder, "sig"), builder.call_method_no_argument(w2, "bytes")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "call",
            builder.sequence(
                builder.let(
                    "fn_write", builder.call_method(builder.use("codec"), "pwrite", builder.field(k, "procedure"))
                ),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            new_w,
                            _fn_call(builder, L, "write", "call_write", w2),
                            _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                builder.let("fn_write", builder.field(k, "write")),
                builder.if_else(
                    L.empty(ib_call(builder, "inputs_of", builder.use("node"))),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                new_w,
                                _fn_call(builder, L, "write", "serial_write", w2),
                                _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
                            ),
                        ),
                    ),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                new_w,
                                builder.let("__res", _fn_call(builder, L, "write", "serial_write", w2)),
                                _results(builder, L, builder.use("__res")),
                                _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                builder.let("fn_write", builder.field(k, "write")),
                builder.if_else(
                    L.empty(ib_call(builder, "inputs_of", builder.use("node"))),
                    ret_code(builder, S(builder, _fn_call(builder, L, "write", "custom_write"))),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                builder.let("__res", _fn_call(builder, L, "write", "custom_write")),
                                _results(builder, L, builder.use("__res")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_code", builder.field(k, "code")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__v", _fn_call(builder, L, "code", "derive")),
                            nn.assign("p_out", builder.use("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("fn_compute", builder.field(k, "compute")),
                builder.if_else(
                    L.empty(ib_call(builder, "inputs_of", builder.use("node"))),
                    ret_code(builder, S(builder, _fn_call(builder, L, "compute", "computed_compute"))),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                builder.let("__res", _fn_call(builder, L, "compute", "computed_compute")),
                                _results(builder, L, builder.use("__res")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "p_in", "input"),
                _ntype(builder, L, "p_in", "it"),
                builder.let("tv", builder.field(k, "value")),
                builder.let("lit", _tag_literal(builder, L, "it")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__v", graft(builder, builder.use("lit"))),
                            nn.assign("p_in", builder.use("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _write_object(builder, L, nn)),
        ("int", _write_int(builder, L, nn, k)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                _ntype(builder, L, "p_in", "it"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.call_method(
                                    builder.if_else(nn.val("p_out"), _l(builder, 1), _l(builder, 0)),
                                    "wrap",
                                    lo(builder, "it"),
                                ),
                            ),
                            nn.assign("p_in", builder.use("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _write_float(builder, L, nn, k)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__b", RT(builder, "utf8", nn.val("p_out"))),
                            nn.assign("p_in", builder.use("__b"), True),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_write_node",
        body(
            builder,
            *node_prelude(builder, L, "gen_write_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def _results(builder, L, res):
    """Snippet: a write function's result spread over the node's inputs."""
    return G(
        builder,
        "gen_results",
        lo(builder, "codec"),
        lo_key(builder, "scope"),
        lo_key(builder, "node"),
        graft(builder, builder.use("st")),
        res,
    )


def _write_array(builder, L, nn, k, elem, nest_write):
    st = nn.st
    w2 = builder.use("__w2")
    body_ = [
        builder.let("__w2", _new_writer(builder, L)),
        builder.foreach(builder.use("__xs"), "__x", builder.sequence(*nest_write(builder.use("__x"), w2))),
        _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
    ]
    return builder.sequence(
        _port(builder, "p_out", "output"),
        *elem_lets(builder, L, elem),
        builder.let("mode", builder.field(k, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_len_lets(builder, L, "p_len"),
                with_len(
                    builder,
                    [builder.let("__xs", nn.val("p_out")), *body_],
                    _checked_len(builder, L, nn, "p_len", builder.field(builder.use("__xs"), "len")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(k, "count")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__xs", nn.val("p_out")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(builder.field(builder.use("__xs"), "len"), lo(builder, "count"))
                                ),
                                throw(
                                    builder,
                                    L,
                                    "count",
                                    [
                                        ("len", builder.field(builder.use("__xs"), "len")),
                                        ("expected", lo(builder, "count")),
                                    ],
                                ),
                            ),
                            *body_,
                        ),
                    ),
                ),
            ),
        ),
        ret_code(builder, S(builder, builder.sequence(builder.let("__xs", nn.val("p_out")), *body_))),
    )


def _write_enum(builder, L, nn, k):
    st = nn.st
    w2 = builder.use("__w2")

    def arm(tag_stmts):
        return builder.sequence(
            *nn.nest_write_state("init"),
            nn.assign("vrp", builder.use("__pl"), True, st=builder.use("__st2"), scope_var="vs"),
            builder.let("__w2", _new_writer(builder, L)),
            nn.run("vs", w2, True),
            _seg_slot(builder, L, st, builder.call_method_no_argument(w2, "bytes")),
            *tag_stmts,
        )

    lit_tag = [builder.let("__tv", graft(builder, builder.use("lit"))), nn.assign("p_tag", builder.use("__tv"), True)]
    vs_lets = lambda vs_expr: [  # noqa: E731
        builder.let("vs", vs_expr),
        builder.let("init", S(builder, G(builder, "gen_init", lo(builder, "codec"), lo_key(builder, "vs")))),
        builder.let("vrp", ib_call(builder, "root_port", builder.use("vs"))),
    ]

    def link(arm_expr):
        return L.set_at(
            builder.use("rest"),
            builder.int_of(0),
            S(
                builder,
                builder.module_builder.match_of(
                    nn.val("p_out"),
                    builder.string("__pl"),
                    [(lo(builder, "vname"), arm_expr)],
                    graft(builder, builder.use("tail")),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        _ntype(builder, L, "p_tag", "tt"),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let(
            "rest",
            L.new_list(
                builder.module_builder.types_code_value(),
                S(
                    builder,
                    builder.module_builder.panic(builder.string("inarybay-dynamic: an enum value of no variant")),
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "default"),
            "d",
            builder.sequence(
                *vs_lets(builder.field(builder.use("d"), "element")),
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("d"), "variant"), "name")
                ),
                builder.let(
                    "p_dummy",
                    ib_call(builder, "port_named", builder.field(builder.use("d"), "dummy"), builder.string("output")),
                ),
                builder.let("tail", L.first(builder.use("rest"))),
                link(
                    arm(
                        [
                            builder.let("__tv", nn.elem_val("vs", "p_dummy")),
                            nn.assign("p_tag", builder.use("__tv"), True),
                        ]
                    )
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "variants"),
            "vr",
            builder.sequence(
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("vr"), "variant"), "name")
                ),
                builder.let("tv", builder.field(builder.use("vr"), "tag")),
                builder.let("lit", _tag_literal(builder, L, "tt")),
                builder.let("tail", L.first(builder.use("rest"))),
                builder.if_else(
                    L.empty(builder.field(builder.use("vr"), "element")),
                    link(builder.sequence(_seg_slot(builder, L, st, L.new_list(L.ubyte_t())), *lit_tag)),
                    builder.sequence(
                        *vs_lets(L.first(builder.field(builder.use("vr"), "element"))), link(arm(lit_tag))
                    ),
                ),
            ),
        ),
        ret_code(builder, L.first(builder.use("rest"))),
    )


def _write_object(builder, L, nn):
    return builder.sequence(
        _port(builder, "p_out", "output"),
        builder.let("codes", L.new_list(code_type(builder))),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "f",
            builder.sequence(
                builder.let("fp", builder.field(builder.use("f"), "port")),
                builder.let(
                    "fk",
                    key(builder, builder.call_method_no_argument(builder.field(builder.use("f"), "field"), "name")),
                ),
                push_code(
                    builder,
                    "codes",
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__fv", builder.module_builder.field(nn.val("p_out"), lo(builder, "fk"))),
                            nn.assign("fp", builder.use("__fv"), True),
                        ),
                    ),
                ),
            ),
        ),
        ret_code(builder, seq_codes(builder, builder.use("codes"))),
    )


def _write_int(builder, L, nn, k):
    def bytes_code():
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let("__v", _wl(builder, nn.val("p_out"))),
                    builder.if_only(
                        builder.not_(
                            RT(
                                builder,
                                "fits",
                                builder.use("__v"),
                                builder.module_builder.operator_mul(lo(builder, "n"), builder.int_of(8)),
                                lo(builder, "signed"),
                            )
                        ),
                        throw(
                            builder,
                            L,
                            "range",
                            [
                                ("value", builder.use("__v")),
                                ("bits", builder.module_builder.operator_mul(lo(builder, "n"), builder.int_of(8))),
                            ],
                        ),
                    ),
                    builder.let("__b", RT(builder, "zeros", lo(builder, "n"))),
                    RT(
                        builder,
                        "int_to_bytes",
                        builder.use("__b"),
                        builder.int_of(0),
                        lo(builder, "n"),
                        lo(builder, "big"),
                        builder.use("__v"),
                    ),
                    nn.assign("p_in", builder.use("__b"), True),
                ),
            ),
        )

    def bits_code():
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let("__v", _wl(builder, nn.val("p_out"))),
                    builder.if_only(
                        builder.not_(RT(builder, "fits", builder.use("__v"), lo(builder, "n"), lo(builder, "signed"))),
                        throw(builder, L, "range", [("value", builder.use("__v")), ("bits", lo(builder, "n"))]),
                    ),
                    builder.let("__iv", builder.call_method(builder.use("__v"), "wrap", lo(builder, "it"))),
                    nn.assign("p_in", builder.use("__iv"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        _ntype(builder, L, "p_in", "it"),
        builder.let("big", builder.field(k, "big")),
        builder.let("signed", builder.field(k, "signed")),
        builder.match_of(
            L.first(builder.field(ib_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            L.panic(builder.string("int "), builder.use("nid"), builder.string(" input must be bytes or bits")),
            entry("bytes", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bytes_code())),
            entry("bits", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bits_code())),
        ),
    )


def _write_float(builder, L, nn, k):
    def code(n):
        bits = (
            _wl(builder, RT(builder, "float_to_bits", nn.val("p_out")))
            if n == 4
            else RT(builder, "double_to_bits", nn.val("p_out"))
        )
        return ret_code(
            builder,
            S(
                builder,
                builder.sequence(
                    builder.let("__bits", bits),
                    builder.let("__b", RT(builder, "zeros", builder.int_of(n))),
                    RT(
                        builder,
                        "int_to_bytes",
                        builder.use("__b"),
                        builder.int_of(0),
                        builder.int_of(n),
                        lo(builder, "big"),
                        builder.use("__bits"),
                    ),
                    nn.assign("p_in", builder.use("__b"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(k, "big")),
        builder.match_of(
            L.first(builder.field(ib_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            L.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__it"), "n"), builder.int_of(4)), code(4), code(8)
                ),
            ),
        ),
    )


def stream_node(builder, L, top):
    nn = N(builder, L)
    io, st = nn.io, nn.st
    k = builder.use("__k")
    nothing = ret_code(builder, S(builder, builder.sequence()))
    plain = ret_code(
        builder,
        S(
            builder,
            builder.sequence(
                builder.let("__s", _seg_get(builder, L, st)),
                builder.call_method(io, "write", builder.use("__s")),
                _bump(builder, st, builder.field(builder.use("__s"), "len")),
            ),
        ),
    )
    fixups = builder.module_builder.field(graft(builder, builder.use("fst")), builder.string("fixups"))
    fixup = lambda end, pos, bytes_: builder.push(  # noqa: E731
        fixups,
        builder.module_builder.as_(
            builder.record(entry("end", L.true() if end else L.false()), entry("pos", pos), entry("bytes", bytes_)),
            up(builder, builder.field(builder.use("fixup_r"), "type")),
        ),
    )
    fst = builder.let(
        "fst",
        L.call(
            "chain",
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("from", builder.use("scope")),
                entry("to", ib_call(builder, "stream_root", builder.use("scope"))),
                entry("st", builder.use("st")),
            ),
        ),
    )
    region_err = throw(
        builder, L, "region", [("len", builder.field(builder.use("__s"), "len")), ("room", builder.use("__pos"))]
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
            builder.sequence(
                builder.let("al", builder.field(k, "alignment")),
                builder.let("sh", builder.field(k, "shift")),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, st)),
                            builder.call_method(io, "write", RT(builder, "zeros", builder.use("__pad"))),
                            _bump(builder, st, builder.use("__pad")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_pos", "pos"),
                fst,
                builder.if_else(
                    builder.field(k, "end"),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                builder.let("__s", _seg_get(builder, L, st)),
                                builder.let("__pos", _wi(builder, nn.val("p_pos"))),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        builder.field(builder.use("__s"), "len"), builder.use("__pos")
                                    ),
                                    region_err,
                                ),
                                fixup(True, builder.use("__pos"), builder.use("__s")),
                            ),
                        ),
                    ),
                    ret_code(
                        builder,
                        S(
                            builder,
                            builder.sequence(
                                builder.let("__s", _seg_get(builder, L, st)),
                                builder.let("__pos", _wi(builder, nn.val("p_pos"))),
                                fixup(False, builder.use("__pos"), builder.use("__s")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                fst,
                builder.let(
                    "maxd",
                    builder.call_method(builder.field(k, "max_distance"), "wrap", builder.module_builder.types_int()),
                ),
                ret_code(
                    builder,
                    S(
                        builder,
                        builder.sequence(
                            builder.let("__s", _seg_get(builder, L, st)),
                            builder.if_only(
                                builder.module_builder.operator_gt(
                                    builder.field(builder.use("__s"), "len"), lo(builder, "maxd")
                                ),
                                throw(
                                    builder,
                                    L,
                                    "region",
                                    [("len", builder.field(builder.use("__s"), "len")), ("room", lo(builder, "maxd"))],
                                ),
                            ),
                            fixup(True, builder.field(builder.use("__s"), "len"), builder.use("__s")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_stream_node",
        body(
            builder,
            *node_prelude(builder, L, "gen_stream_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def fn_args(builder, L, top):
    """`gen_args((codec, scope, node, st, io, mode))`: the argument record of the node's function (see ARG_MODES):
    `{ctx, inputs, context}` and kin, `inputs`/`context` the value of a single port, a tuple of several, `()` for
    none; a procedure call's `{reader, offset, <params>}` or `{writer, value, <params>}`.
    `gen_results((codec, scope, node, st, res))`: a write function's result stored to the node's inputs (one value,
    or a tuple stored in the node's result slot first, each input then taking its element)."""
    ck = builder.module_builder.types_constkey()
    st_v = builder.use("st")

    def put(name, cv):
        return builder.call_method(
            builder.use("rf"),
            "put",
            builder.tuple(
                key(builder, builder.string(name)), builder.eresult_ok(builder.module_builder.types_code_value(), cv)
            ),
        )

    ctx = lambda writing: S(builder, ctx_value(builder, L, graft(builder, st_v), writing))  # noqa: E731
    io = graft(builder, builder.use("io"))
    ins = tuple_cv(builder, L, ib_call(builder, "inputs_of", builder.use("node")), st_v)
    ctxs = tuple_cv(builder, L, ib_call(builder, "contexts_of", builder.use("node")), st_v)

    def mode(m, *stmts):
        return builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(ARG_MODES[m])), builder.sequence(*stmts)
        )

    rv = record_target(builder, builder.use("rf"))
    params = (
        builder.let(
            "proc",
            builder.match_of(
                builder.field(builder.use("node"), "kind"),
                "__ck",
                L.panic(builder.string("not a call node")),
                entry("call", builder.field(builder.use("__ck"), "procedure")),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("proc"), "params"),
            "pp",
            builder.sequence(
                builder.let(
                    "cp", ib_call(builder, "port_named", builder.use("node"), builder.field(builder.use("pp"), "name"))
                ),
                builder.call_method(
                    builder.use("rf"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("pp"), "name")),
                        builder.eresult_ok(
                            builder.module_builder.types_code_value(),
                            S(
                                builder,
                                G(
                                    builder,
                                    "gen_val",
                                    lo(builder, "codec"),
                                    lo_key(builder, "scope"),
                                    lo_key(builder, "cp"),
                                    graft(builder, st_v),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    p_out_val = S(
        builder,
        G(
            builder,
            "gen_val",
            lo(builder, "codec"),
            lo_key(builder, "scope"),
            lo_key(builder, "p_out"),
            graft(builder, st_v),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_args",
        body(
            builder,
            *args(
                builder,
                "gen_args",
                [
                    ("codec", codec_spec(builder)),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("st", None),
                    ("io", None),
                    ("mode", "int"),
                ],
            ),
            builder.let("nid", builder.field(builder.use("node"), "id")),
            builder.let(
                "rf",
                builder.map_new(
                    ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
                ),
            ),
            # a procedure's argument record is cast to its function's argument type
            mode(
                "call_read",
                put("reader", S(builder, io)),
                put("offset", S(builder, _offset(builder, graft(builder, st_v)))),
                *params,
                ret_code(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            L.call("proc_args_type", builder.use("codec"), builder.use("proc"), L.true()),
                            rv,
                        ),
                    ),
                ),
            ),
            mode(
                "call_write",
                put("writer", S(builder, io)),
                builder.let("p_out", ib_call(builder, "port_named", builder.use("node"), builder.string("output"))),
                put("value", p_out_val),
                *params,
                ret_code(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            L.call("proc_args_type", builder.use("codec"), builder.use("proc"), L.false()),
                            rv,
                        ),
                    ),
                ),
            ),
            mode(
                "serial_read",
                put("ctx", ctx(False)),
                put("reader", S(builder, io)),
                put("inputs", ins),
                put("context", ctxs),
            ),
            mode(
                "serial_write",
                put("ctx", ctx(True)),
                put("writer", S(builder, io)),
                builder.let("p_out", ib_call(builder, "port_named", builder.use("node"), builder.string("output"))),
                put("value", p_out_val),
                put("context", ctxs),
            ),
            mode("custom_read", put("ctx", ctx(False)), put("inputs", ins), put("context", ctxs)),
            mode(
                "custom_write",
                put("ctx", ctx(True)),
                builder.let("p_out", ib_call(builder, "port_named", builder.use("node"), builder.string("output"))),
                put("value", p_out_val),
                put("context", ctxs),
            ),
            mode("derive", put("ctx", ctx(False)), put("context", ctxs)),
            mode("check", put("ctx", ctx(False)), put("inputs", ctxs)),
            mode("computed_check", put("ctx", ctx(False)), put("inputs", ins), put("context", ctxs)),
            mode("computed_compute", put("ctx", ctx(True)), put("context", ctxs)),
            ret_code(builder, rv),
        ),
    )
    res = graft(builder, builder.use("res"))
    st = graft(builder, st_v)
    cf_impl(
        builder,
        top,
        "gen_results",
        body(
            builder,
            *args(
                builder,
                "gen_results",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("st", None), ("res", None)],
            ),
            builder.let("ins", ib_call(builder, "inputs_of", builder.use("node"))),
            builder.if_only(
                builder.equal(L.length(builder.use("ins")), builder.int_of(1)),
                builder.sequence(
                    builder.let("p0", L.first(builder.use("ins"))),
                    ret_code(
                        builder,
                        S(
                            builder,
                            G(
                                builder,
                                "gen_assign",
                                lo(builder, "codec"),
                                lo_key(builder, "scope"),
                                lo_key(builder, "p0"),
                                st,
                                res,
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("rk", L.call("slot_key", builder.string("r"), builder.field(builder.use("node"), "uid"))),
            builder.let(
                "rt",
                builder.call_method(
                    builder.use("codec"), "slot_type", builder.tuple(builder.use("scope"), builder.use("rk"))
                ),
            ),
            builder.let("codes", L.new_list(code_type(builder))),
            push_code(
                builder,
                "codes",
                S(builder, cell_set(builder, st, lo(builder, "rk"), res)),
            ),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                builder.use("ins"),
                "pi",
                builder.sequence(
                    builder.let(
                        "ik",
                        builder.call(
                            builder.eval_builtin("constkey_int"),
                            builder.call_method(builder.use("i"), "wrap", builder.module_builder.types_long()),
                        ),
                    ),
                    push_code(
                        builder,
                        "codes",
                        S(
                            builder,
                            builder.sequence(
                                builder.let(
                                    "__r",
                                    builder.module_builder.field(
                                        cell_get(builder, st, lo(builder, "rk")), lo(builder, "ik")
                                    ),
                                ),
                                G(
                                    builder,
                                    "gen_assign",
                                    lo(builder, "codec"),
                                    lo_key(builder, "scope"),
                                    lo_key(builder, "pi"),
                                    st,
                                    builder.use("__r"),
                                    builder.boolean(True),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            ret_code(builder, seq_codes(builder, builder.use("codes"))),
        ),
    )
