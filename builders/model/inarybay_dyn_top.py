"""inarybay-dynamic.atz, part five: the generated functions (top level scopes' readers and writers, procedures'),
`build` and the `read`/`write` constant functions. See inarybay_dynamic.py."""

from ..eco_mb import p
from ..target_mb import body, code_none, code_t, cv_of, errs_t, graft, loc, t
from .inarybay_dyn_code import _new_writer, _offset
from .inarybay_dyn_gen import (
    G,
    S,
    cell_set,
    args,
    codec_spec,
    ib,
    ib_call,
    key,
    lo,
    lo_key,
    push_code,
    ret_code,
    seq_codes,
    up,
)
from .gen import cf_impl


def _root_lets(e, L):
    """Host lets: the scope's root port `rp`, its slot key `rk` and value type `rt` (a root held in a serial range
    has no variable: a schema error, as in the crate)."""
    return [
        e.let("rp", ib_call(e, "root_port", e.v("scope"))),
        e.let("rnet", ib_call(e, "net_of", e.v("rp"))),
        e.match_of(
            e.fld(e.v("rnet"), "store"),
            "__rs",
            L.panic(
                e.s("the root of "),
                e.fld(e.v("scope"), "id"),
                e.s(" is connected to a serial range directly and has no variable"),
            ),
            p("var", e.seq()),
        ),
        e.let("rk", L.call("slot_key", e.s("n"), e.fld(e.v("rnet"), "uid"))),
        e.let("rt", L.call("net_type", e.v("codec"), e.v("rnet"))),
        e.let("init", S(e, G(e, "gen_init", lo(e, "codec"), lo_key(e, "scope")))),
    ]


def tops(e, L, top):
    set_root = lambda st, value: cell_set(e, st, lo(e, "rk"), value)  # noqa: E731
    st = e.v("__st")
    cf_impl(
        e,
        top,
        "gen_read_top",
        body(
            e,
            *args(e, "gen_read_top", [("codec", codec_spec(e)), ("scope", "scope"), ("r", None)]),
            *_root_lets(e, L),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__top",
                        e.seq(
                            e.let("__st", graft(e, e.v("init"))),
                            G(e, "gen_scope", lo(e, "codec"), lo_key(e, "scope"), graft(e, e.v("r")), st, e.b(False)),
                            e.mb.return_to(
                                "__top", G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "rp"), st)
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    # the message is written into a buffer of its own (regions positioned in it are placed after the rest), then
    # to the writer
    cf_impl(
        e,
        top,
        "gen_write_top",
        body(
            e,
            *args(e, "gen_write_top", [("codec", codec_spec(e)), ("scope", "scope"), ("w", None), ("v", None)]),
            *_root_lets(e, L),
            ret_code(
                e,
                S(
                    e,
                    e.seq(
                        e.let("__st", graft(e, e.v("init"))),
                        set_root(st, graft(e, e.v("v"))),
                        e.let("__w2", _new_writer(e, L)),
                        G(e, "gen_scope", lo(e, "codec"), lo_key(e, "scope"), e.v("__w2"), st, e.b(True)),
                        e.call_m(graft(e, e.v("w")), "write", e.call_m0(e.v("__w2"), "bytes")),
                    ),
                ),
            ),
        ),
    )
    # gen_params((codec, scope, st, a)): the procedure's parameters taken from its argument record
    a_ = graft(e, e.v("a"))
    cf_impl(
        e,
        top,
        "gen_params",
        body(
            e,
            *args(e, "gen_params", [("codec", codec_spec(e)), ("scope", "scope"), ("st", None), ("a", None)]),
            e.let("codes", L.new_list(code_t(e))),
            e.foreach(
                e.fld(e.v("scope"), "params"),
                "pp",
                e.seq(
                    e.let("pnet", ib_call(e, "net_of", e.fld(e.v("pp"), "port"))),
                    e.let("pk", L.call("slot_key", e.s("n"), e.fld(e.v("pnet"), "uid"))),
                    e.let("pt", L.call("net_type", e.v("codec"), e.v("pnet"))),
                    e.let("pn", key(e, e.fld(e.v("pp"), "name"))),
                    push_code(
                        e,
                        "codes",
                        S(
                            e,
                            cell_set(e, graft(e, e.v("st")), lo(e, "pk"), e.mb.field(a_, lo(e, "pn"))),
                        ),
                    ),
                ),
            ),
            ret_code(e, seq_codes(e, e.v("codes"))),
        ),
    )
    cf_impl(
        e,
        top,
        "gen_proc_read",
        body(
            e,
            *args(e, "gen_proc_read", [("codec", codec_spec(e)), ("scope", "scope"), ("a", None)]),
            *_root_lets(e, L),
            e.let("ret_t", L.call("proc_ret_type", e.v("codec"), e.v("scope"))),
            # the argument record is cast to its type to be bound (an argument record is not a value)
            e.let("pat", L.call("proc_args_type", e.v("codec"), e.v("scope"), L.true())),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__top",
                        e.seq(
                            e.let("__a", e.mb.as_(a_, lo(e, "pat"))),
                            e.let("__st", graft(e, e.v("init"))),
                            e.mb.set(_offset(e, st), e.mb.field(e.v("__a"), e.s("offset"))),
                            e.mb.set(e.mb.field(st, e.s("start")), e.mb.field(e.v("__a"), e.s("offset"))),
                            G(e, "gen_params", lo(e, "codec"), lo_key(e, "scope"), st, e.v("__a")),
                            G(
                                e,
                                "gen_scope",
                                lo(e, "codec"),
                                lo_key(e, "scope"),
                                e.mb.field(e.v("__a"), e.s("reader")),
                                st,
                                e.b(False),
                            ),
                            e.mb.return_to(
                                "__top",
                                e.mb.as_(
                                    e.rec(
                                        p(
                                            "value",
                                            G(e, "gen_val", lo(e, "codec"), lo_key(e, "scope"), lo_key(e, "rp"), st),
                                        ),
                                        p("offset", _offset(e, st)),
                                    ),
                                    lo(e, "ret_t"),
                                ),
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
        "gen_proc_write",
        body(
            e,
            *args(e, "gen_proc_write", [("codec", codec_spec(e)), ("scope", "scope"), ("a", None)]),
            *_root_lets(e, L),
            e.let("pat", L.call("proc_args_type", e.v("codec"), e.v("scope"), L.false())),
            ret_code(
                e,
                S(
                    e,
                    e.seq(
                        e.let("__a", e.mb.as_(a_, lo(e, "pat"))),
                        e.let("__st", graft(e, e.v("init"))),
                        G(e, "gen_params", lo(e, "codec"), lo_key(e, "scope"), st, e.v("__a")),
                        set_root(st, e.mb.field(e.v("__a"), e.s("value"))),
                        G(
                            e,
                            "gen_scope",
                            lo(e, "codec"),
                            lo_key(e, "scope"),
                            e.mb.field(e.v("__a"), e.s("writer")),
                            st,
                            e.b(True),
                        ),
                    ),
                ),
            ),
        ),
    )


def build(e, L, top):
    """`collect((codec, scope, order))`: the scope and those nested in it registered (scopes, nodes, ports, nets) in
    `order`, parents first; `proc_ret_type((codec, procedure))` a procedure reader's result type {value, offset};
    `build({schema, graph})` the codec."""
    T = lambda n: ib(e, "types", n)  # noqa: E731
    ck = e.mb.types_constkey()
    put = lambda map_, k, v: e.call_m(map_, "put", e.tup(key(e, k), v))  # noqa: E731
    c = L.argn(0)
    L.func(
        top,
        "collect",
        e.tup(t(e, "codec"), T("scope"), e.list_type(T("scope"))),
        None,
        e.seq(
            put(e.call_m0(c, "scopes"), e.fld(L.argn(1), "uid"), L.argn(1)),
            e.push(L.argn(2), L.argn(1)),
            e.foreach(
                e.fld(L.argn(1), "nodes"),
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
                    e.foreach(ib_call(e, "nested", e.v("__n")), "__s", L.call("collect", c, e.v("__s"), L.argn(2))),
                ),
            ),
        ),
    )
    L.func(
        top,
        "proc_ret_type",
        e.tup(t(e, "codec"), T("scope")),
        e.mb.eval_type(),
        e.seq(
            e.let("__m", e.map_new(ck, e.mb.eval_type())),
            e.call_m(
                e.v("__m"),
                "put",
                e.tup(
                    key(e, e.s("value")),
                    L.call("net_type", c, ib_call(e, "net_of", ib_call(e, "root_port", L.argn(1)))),
                ),
            ),
            e.call_m(e.v("__m"), "put", e.tup(key(e, e.s("offset")), e.mb.as_(L.int_t(), e.mb.eval_type()))),
            e.ret(e.call(e.mb.builtin("types", "record"), e.v("__m"))),
        ),
    )
    typeof = e.lower(e.fld(e.v("tmd"), "typeof"))
    value_map = e.call_m(e.map_type(ck, e.mb.eval_value()), "new", e.rec())
    slot_t = e.lower(e.fld(e.v("slot_r"), "type"))
    err_t = e.lower(e.fld(e.v("err_r"), "type"))

    def gen_body(name, *extra):
        return e.stage(
            e.call(e.lower(e.lower(e.fld(e.v(name + "_b"), "func"))), e.tup(e.lower(e.v("c")), lo_key(e, "s"), *extra))
        )

    slot = lambda k_, t_: e.mb.as_(e.rec(p("key", k_), p("type", t_)), slot_t)  # noqa: E731
    slots_of = lambda s: e.call_m(e.call_m0(e.v("c"), "slots"), "get", key(e, e.fld(s, "uid")))  # noqa: E731
    all_tops = lambda body_: e.seq(  # noqa: E731
        e.foreach(e.fld(L.arg("schema"), "tops"), "s", body_),
        e.foreach(e.fld(L.arg("schema"), "procs"), "s", body_),
    )
    is_custom = lambda n: e.match_of(  # noqa: E731
        e.fld(n, "kind"),
        "__ck",
        L.false(),
        p("custom", L.true()),
        p("serial_custom", L.true()),
        p("computed", L.true()),
    )
    impl = lambda arg_t, ret_t, body_: e.rec(  # noqa: E731
        p("arg", arg_t),
        p("ret", ret_t),
        p("impl_body", body_),
        p("exception_type", e.mb.opt_some_type(err_t)),
        p("description", e.opt_none(L.str_t())),
    )
    L.func(
        top,
        "build",
        e.rec(p("schema", T("schema")), p("graph", e.fld(e.v("tmd"), "graph", "type"))),
        t(e, "codec"),
        e.seq(
            ib_call(e, "validate_schema", L.arg("schema")),
            e.let("d0", e.define()),
            e.let("fb_t", e.call(typeof, e.call_m(e.v("d0"), "func", e.s("inarybay probe")))),
            e.let("dc", e.define()),
            e.let(
                "c",
                e.call(
                    e.lower(e.fld(e.v("codec"), "new")),
                    e.rec(
                        p("schema", L.arg("schema")),
                        p("graph", L.arg("graph")),
                        p("states", e.call_m(e.map_type(ck, e.mb.eval_type()), "new", e.rec())),
                        p("slots", e.call_m(e.map_type(ck, e.list_type(slot_t)), "new", e.rec())),
                        p("nets", e.call_m(e.map_type(ck, e.lower(T("net"))), "new", e.rec())),
                        p("scopes", e.call_m(e.map_type(ck, e.lower(T("scope"))), "new", e.rec())),
                        p("nodes", e.call_m(e.map_type(ck, e.lower(T("node"))), "new", e.rec())),
                        p("ports", e.call_m(e.map_type(ck, e.lower(T("port"))), "new", e.rec())),
                        p("readers", value_map),
                        p("writers", value_map),
                        p("preads", value_map),
                        p("pwrites", value_map),
                    ),
                ),
            ),
            e.let("order", e.list_new(e.lower(T("scope")))),
            all_tops(L.call("collect", e.v("c"), e.v("s"), e.v("order"))),
            # the slots: each net held in a variable by the scope owning it, each serial node's segment, each
            # custom-like node's write result when it has several inputs
            e.foreach(e.v("order"), "s", put(e.call_m0(e.v("c"), "slots"), e.fld(e.v("s"), "uid"), e.list_new(slot_t))),
            all_tops(
                e.foreach(
                    ib_call(e, "all_nets", e.v("s")),
                    "net",
                    e.match_of(
                        e.fld(e.v("net"), "store"),
                        "__st",
                        e.seq(),
                        p(
                            "var",
                            e.if_only(
                                L.nonempty(e.fld(e.v("net"), "type")),
                                e.push(
                                    slots_of(ib_call(e, "owner", e.v("net"))),
                                    slot(
                                        L.call("slot_key", e.s("n"), e.fld(e.v("net"), "uid")),
                                        L.call("net_type", e.v("c"), e.v("net")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.v("order"),
                "s",
                e.seq(
                    e.foreach(
                        e.fld(e.v("s"), "serial_nodes"),
                        "n",
                        e.push(
                            slots_of(e.v("s")),
                            slot(
                                L.call("slot_key", e.s("s"), e.fld(e.v("n"), "uid")),
                                e.mb.as_(L.ubytes_t(), e.mb.eval_type()),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.fld(e.v("s"), "nodes"),
                        "n",
                        e.if_only(
                            L.and_(
                                is_custom(e.v("n")),
                                e.mb.operator_gt(L.length(ib_call(e, "inputs_of", e.v("n"))), e.int_of(1)),
                            ),
                            e.seq(
                                e.let("pm", e.map_new(ck, e.mb.eval_type())),
                                e.let("pi", e.rec(p("v", e.int_of(0)))),
                                e.foreach(
                                    ib_call(e, "inputs_of", e.v("n")),
                                    "ip",
                                    e.seq(
                                        e.call_m(
                                            e.v("pm"),
                                            "put",
                                            e.tup(
                                                e.call(
                                                    e.eval_builtin("constkey_int"),
                                                    e.call_m(e.fld(e.v("pi"), "v"), "wrap", L.long_t()),
                                                ),
                                                L.call("net_type", e.v("c"), ib_call(e, "net_of", e.v("ip"))),
                                            ),
                                        ),
                                        e.incr(e.fld(e.v("pi"), "v")),
                                    ),
                                ),
                                e.push(
                                    slots_of(e.v("s")),
                                    slot(
                                        L.call("slot_key", e.s("r"), e.fld(e.v("n"), "uid")),
                                        e.call(e.mb.builtin("types", "record"), e.v("pm")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # the state records, parents first
            e.foreach(
                e.v("order"),
                "s",
                e.seq(
                    e.let("fm", e.map_new(ck, e.mb.eval_type())),
                    e.call_m(e.v("fm"), "put", e.tup(key(e, e.s("offset")), e.mb.as_(L.int_t(), e.mb.eval_type()))),
                    e.call_m(e.v("fm"), "put", e.tup(key(e, e.s("start")), e.mb.as_(L.int_t(), e.mb.eval_type()))),
                    e.foreach(
                        e.fld(e.v("s"), "parent"),
                        "__pp",
                        e.call_m(
                            e.v("fm"),
                            "put",
                            e.tup(
                                key(e, e.s("parent")),
                                e.mb.as_(
                                    e.list_type(e.call_m(e.v("c"), "state", e.fld(e.v("__pp"), "scope"))),
                                    e.mb.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        L.and_(ib_call(e, "is_stream_root", e.v("s")), ib_call(e, "needs_seek", e.v("s"))),
                        e.call_m(
                            e.v("fm"),
                            "put",
                            e.tup(
                                key(e, e.s("fixups")),
                                e.mb.as_(e.list_type(e.lower(e.fld(e.v("fixup_r"), "type"))), e.mb.eval_type()),
                            ),
                        ),
                    ),
                    e.foreach(
                        slots_of(e.v("s")),
                        "sl",
                        e.call_m(
                            e.v("fm"),
                            "put",
                            e.tup(
                                e.fld(e.v("sl"), "key"),
                                e.mb.as_(e.list_type(e.fld(e.v("sl"), "type")), e.mb.eval_type()),
                            ),
                        ),
                    ),
                    e.let("rb", e.call_m(e.v("dc"), "record", e.cat(e.fld(e.v("s"), "id"), e.s(" state")))),
                    e.call_m(e.v("rb"), "impl", e.call(e.mb.builtin("types", "record"), e.v("fm"))),
                    put(e.call_m0(e.v("c"), "states"), e.fld(e.v("s"), "uid"), e.fld(e.v("rb"), "type")),
                ),
            ),
            # the functions, every one declared before any body (procedures call each other and themselves)
            e.let("fbs", e.list_new(e.v("fb_t"))),
            e.let("fss", e.list_new(e.lower(T("scope")))),
            e.let("fks", e.list_new(L.int_t())),
            e.foreach(
                e.fld(L.arg("schema"), "tops"),
                "s",
                e.seq(
                    e.let("cfg", L.unwrap(e.fld(e.v("s"), "config"), e.s("a top level scope without a config"))),
                    e.if_only(
                        e.fld(e.v("cfg"), "read"),
                        e.seq(
                            e.let("fb", e.call_m(e.v("dc"), "func", e.cat(e.s("read_"), e.fld(e.v("cfg"), "prefix")))),
                            put(e.call_m0(e.v("c"), "readers"), e.fld(e.v("cfg"), "prefix"), e.fld(e.v("fb"), "func")),
                            e.push(e.v("fbs"), e.v("fb")),
                            e.push(e.v("fss"), e.v("s")),
                            e.push(e.v("fks"), e.int_of(0)),
                        ),
                    ),
                    e.if_only(
                        e.fld(e.v("cfg"), "write"),
                        e.seq(
                            e.let("fb", e.call_m(e.v("dc"), "func", e.cat(e.s("write_"), e.fld(e.v("cfg"), "prefix")))),
                            put(e.call_m0(e.v("c"), "writers"), e.fld(e.v("cfg"), "prefix"), e.fld(e.v("fb"), "func")),
                            e.push(e.v("fbs"), e.v("fb")),
                            e.push(e.v("fss"), e.v("s")),
                            e.push(e.v("fks"), e.int_of(1)),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(L.arg("schema"), "procs"),
                "s",
                e.seq(
                    e.let("fb", e.call_m(e.v("dc"), "func", e.cat(e.s("proc_read_"), e.fld(e.v("s"), "id")))),
                    put(e.call_m0(e.v("c"), "preads"), e.fld(e.v("s"), "uid"), e.fld(e.v("fb"), "func")),
                    e.push(e.v("fbs"), e.v("fb")),
                    e.push(e.v("fss"), e.v("s")),
                    e.push(e.v("fks"), e.int_of(2)),
                    e.let("fb2", e.call_m(e.v("dc"), "func", e.cat(e.s("proc_write_"), e.fld(e.v("s"), "id")))),
                    put(e.call_m0(e.v("c"), "pwrites"), e.fld(e.v("s"), "uid"), e.fld(e.v("fb2"), "func")),
                    e.push(e.v("fbs"), e.v("fb2")),
                    e.push(e.v("fss"), e.v("s")),
                    e.push(e.v("fks"), e.int_of(3)),
                ),
            ),
            L.for_range(
                "__fl",
                "i",
                L.length(e.v("fbs")),
                e.let("fb", L.get(e.v("fbs"), e.v("i"))),
                e.let("s", L.get(e.v("fss"), e.v("i"))),
                e.let("fk", L.get(e.v("fks"), e.v("i"))),
                e.let("rt", L.call("net_type", e.v("c"), ib_call(e, "net_of", ib_call(e, "root_port", e.v("s"))))),
                e.if_only(
                    e.eq(e.v("fk"), e.int_of(0)),
                    e.call_m(
                        e.v("fb"),
                        "impl",
                        impl(
                            e.lower(t(e, "reader")),
                            e.option_type_lowered_some(e.v("rt")),
                            gen_body("gen_read_top", e.v("arg")),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.v("fk"), e.int_of(1)),
                    e.call_m(
                        e.v("fb"),
                        "impl",
                        impl(
                            e.tup(e.lower(t(e, "writer")), e.v("rt")),
                            e.option_type_lowered_none(),
                            gen_body("gen_write_top", e.mb.field(e.v("arg"), e.n(0)), e.mb.field(e.v("arg"), e.n(1))),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.v("fk"), e.int_of(2)),
                    e.call_m(
                        e.v("fb"),
                        "impl",
                        impl(
                            L.call("proc_args_type", e.v("c"), e.v("s"), L.true()),
                            e.option_type_lowered_some(L.call("proc_ret_type", e.v("c"), e.v("s"))),
                            gen_body("gen_proc_read", e.v("arg")),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.v("fk"), e.int_of(3)),
                    e.call_m(
                        e.v("fb"),
                        "impl",
                        impl(
                            L.call("proc_args_type", e.v("c"), e.v("s"), L.false()),
                            e.option_type_lowered_none(),
                            gen_body("gen_proc_write", e.v("arg")),
                        ),
                    ),
                ),
            ),
            e.finish(e.v("dc")),
            e.ret(e.v("c")),
        ),
        # a definition function: module code calls it, and its set's errors are thrown there
        exc=errs_t(e),
    )


def read_write(e, L, top):
    """`read((codec, prefix, bytes))` -> the value and `write((codec, prefix, value))` -> the bytes."""
    cf_impl(
        e,
        top,
        "read",
        body(
            e,
            *args(e, "inarybay_dynamic.read", [("codec", codec_spec(e)), ("prefix", "str"), ("bytes", None)]),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "reader", e.v("prefix")))),
            ret_code(
                e,
                S(
                    e,
                    e.call(
                        graft(e, e.v("fn")),
                        e.call(
                            up(e, e.fld(e.v("reader"), "new")),
                            e.rec(
                                p("bytes", graft(e, e.v("bytes"))), p("pos", e.int_of(0)), p("end_tail", e.int_of(0))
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
        "write",
        body(
            e,
            *args(e, "inarybay_dynamic.write", [("codec", codec_spec(e)), ("prefix", "str"), ("v", None)]),
            e.let("fn", cv_of(e, code_none(e, loc(e)), e.call_m(e.v("codec"), "writer", e.v("prefix")))),
            ret_code(
                e,
                S(
                    e,
                    e.mb.labeled(
                        "__w",
                        e.seq(
                            e.let("__wr", _new_writer(e, L)),
                            e.call(graft(e, e.v("fn")), e.tup(e.v("__wr"), graft(e, e.v("v")))),
                            e.mb.return_to("__w", e.call_m0(e.v("__wr"), "bytes")),
                        ),
                    ),
                ),
            ),
        ),
    )
