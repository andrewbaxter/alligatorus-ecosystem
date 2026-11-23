"""Shared expression-part builders of the good-ormning ports (sqlite, pg, mariadb): the expression helpers and case
builders the dialects' `expr.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import p
from .common import text, tid, tok, ts
from .schema_common import SEP

PREFIX_OPS = [("bitwise_not", "BitwiseNot", "~"), ("minus", "Minus", "-"), ("not", "Not", "not")]


def bkey(L, b):
    e = L.e
    return L.cat(e.fld(b, "table_id"), SEP, e.fld(b, "id"))


def err(L, ctx_errs, path, *msg):
    e = L.e
    return L.m(ctx_errs, "err", e.tup(path, L.cat(*msg)))


def cerr(L, path, *msg):
    return err(L, L.g(L.a(0), "errs"), path, *msg)


def pp(L, path, *seg):
    e = L.e
    return L.call("path_push", e.tup(path, L.cat(*seg)))


def prim(L, t):
    e = L.e
    return e.fld(t, "type", "type")


def pdebug(L, t):
    return L.call("prim_debug", prim(L, t))


def opt_debug(L, o):
    e = L.e
    return L.match(o, "od", [("some", L.cat("Some(", L.call("str_debug", e.v("od")), ")")), ("none", L.s("None"))])


def an(L, flag):
    return L.cond(flag, L.s(""), L.s("not "))


def one_bt(L, t):
    return L.new_list("bt", L.mk("bt", p("binding", empty_binding(L)), p("type", t)))


def empty_binding(L):
    return L.mk("binding", p("id", L.s("")), p("table_id", L.s("")))


def simple(L, tag, opt=None):
    return L.mk(
        "type",
        p("arr", L.false()),
        p("opt", opt if opt is not None else L.false()),
        p("type", L.mk("type_simple", p("custom", L.none("str")), p("type", L.var("type_prim", tag)))),
    )


def build(L, ctx, path, scope, x):
    e = L.e
    return L.call("expr_build", e.tup(ctx, path, scope, x))


def built(L, type_list, sql):
    return L.mk("built", p("type", type_list), p("sql", sql))


def empty_built(L):
    return built(L, L.new_list("bt"), L.s(""))


def any_opt(L, *lists):
    """Whether any type in the bt lists is optional."""
    e = L.e
    lbl = L.label("ao")
    return e.mb.labeled(
        lbl,
        e.seq(
            *[L.each(x, "aoe", L.if_(e.fld(e.v("aoe"), "type", "opt"), e.mb.return_to(lbl, L.true()))) for x in lists],
            e.mb.return_to(lbl, L.false()),
        ),
    )


def lit(L, tag, sql):
    return L.ret(built(L, one_bt(L, simple(L, tag)), sql))


def field_ref_debug(L, f):
    e = L.e
    return L.cat(
        "FieldRef { field_id: ",
        L.call("str_debug", e.fld(f, "field_id")),
        ", table_id: ",
        L.call("str_debug", e.fld(f, "table_id")),
        " }",
    )


def sub(L, ctx, path, scope, name, x, seg):
    """`let name = build(L, x)` under the path segment `seg` (a string or cat parts tuple)."""
    e = L.e
    segs = seg if isinstance(seg, tuple) else (seg,)
    return e.let(name, build(L, ctx, pp(L, path, *segs), scope, x))


def order_list(L, ctx, path, scope, t, list_, seg):
    e = L.e
    return e.seq(
        L.cell("oi", L.int_(0)),
        L.each(
            list_,
            "ob",
            L.if_(L.lt(L.int_(0), L.cv("oi")), ts(L, t, ",")),
            e.let("obb", build(L, ctx, pp(L, path, seg, L.to_s(L.cv("oi"))), scope, e.fld(e.v("ob"), "expr"))),
            ts(L, t, e.fld(e.v("obb"), "sql")),
            ts(L, t, L.call("order_sql", e.fld(e.v("ob"), "order"))),
            L.cset("oi", L.add(L.cv("oi"), L.int_(1))),
        ),
    )


def call_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        ts(L, e.v("out"), e.fld(v, "func")),
        ts(L, e.v("out"), "("),
        L.if_(e.fld(v, "distinct"), ts(L, e.v("out"), "distinct")),
        e.let("arg_types", L.new_list(("list", "bt"))),
        L.cell("i", L.int_(0)),
        L.each(
            e.fld(v, "args"),
            "ca",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), ",")),
            e.let("cb", build(L, ctx, pp(L, path, "Call arg ", L.to_s(L.cv("i"))), scope, e.v("ca"))),
            ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
            L.push(e.v("arg_types"), e.fld(e.v("cb"), "type")),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        L.if_(
            L.lt(L.int_(0), L.len_(e.fld(v, "order_by"))),
            ts(L, e.v("out"), "order by"),
            order_list(L, ctx, path, scope, e.v("out"), e.fld(v, "order_by"), "Call order by "),
        ),
        ts(L, e.v("out"), ")"),
        e.match_of(
            e.fld(v, "filter"),
            "flt",
            e.seq(),
            (
                "some",
                e.seq(
                    ts(L, e.v("out"), "filter (where"),
                    e.let("fb", build(L, ctx, pp(L, path, "Filter"), scope, e.v("flt"))),
                    L.call("check_bool", e.tup(ctx, pp(L, path, "Filter"), e.fld(e.v("fb"), "type"))),
                    ts(L, e.v("out"), e.fld(e.v("fb"), "sql")),
                    ts(L, e.v("out"), ")"),
                ),
            ),
        ),
        L.ret(
            built(
                L,
                e.call(
                    e.fld(L.TL("compute_type"), "compute"),
                    e.tup(e.fld(v, "compute_type"), ctx, path, e.v("arg_types")),
                ),
                text(L, e.v("out")),
            )
        ),
    )


def window_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "wb", e.fld(v, "expr"), "Window expr"),
        ts(L, e.v("out"), e.fld(e.v("wb"), "sql")),
        ts(L, e.v("out"), "over ("),
        L.cell("first", L.true()),
        *window_spec_body(L, ctx, path, scope, v, partial(order_list, L, ctx, path, scope)),
        ts(L, e.v("out"), ")"),
        L.ret(built(L, e.fld(e.v("wb"), "type"), text(L, e.v("out")))),
    )


def select_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        ts(L, e.v("out"), "("),
        e.let("in_set_op", L.is_tag(e.v("parent"), ["in_list"])),
        L.m(ctx, "push_outer", L.call("scope_clone", scope)),
        e.let("sb", L.call("select_build", e.tup(v, ctx, pp(L, path, "Subselect"), L.var("res_count", "many")))),
        L.m(ctx, "pop_outer"),
        ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
        ts(L, e.v("out"), ")"),
        e.let("t", L.new_list("bt")),
        L.each(
            e.fld(e.v("sb"), "type"),
            "x",
            L.push(
                e.v("t"),
                L.cond(
                    e.v("in_set_op"),
                    e.v("x"),
                    L.mk(
                        "bt",
                        p("binding", e.fld(e.v("x"), "binding")),
                        p("type", L.with_flag(e.fld(e.v("x"), "type"), "opt", L.true())),
                    ),
                ),
            ),
        ),
        L.ret(built(L, e.v("t"), text(L, e.v("out")))),
    )


def exists_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        ts(L, e.v("out"), "exists ("),
        L.m(ctx, "push_outer", L.call("scope_clone", scope)),
        e.let("sb", L.call("select_build", e.tup(v, ctx, pp(L, path, "Exists"), L.var("res_count", "many")))),
        L.m(ctx, "pop_outer"),
        ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
        ts(L, e.v("out"), ")"),
        L.ret(built(L, one_bt(L, simple(L, "bool")), text(L, e.v("out")))),
    )


def collate_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "cb", e.fld(v, "e"), "Collate"),
        ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
        ts(L, e.v("out"), "collate"),
        ts(L, e.v("out"), L.cat('"', L.call("str_replace", e.tup(e.fld(v, "collation"), L.s('"'), L.s('""'))), '"')),
        L.ret(built(L, e.fld(e.v("cb"), "type"), text(L, e.v("out")))),
    )


def check_str(L, ctx, path, scope, bt_list, seg):
    e = L.e
    return e.match_of(
        L.call("assert_scalar", e.tup(L.g(ctx, "errs"), pp(L, path, seg), bt_list)),
        "gt",
        None,
        (
            "some",
            L.drop(L.call("check_general_same_type", e.tup(ctx, pp(L, path, seg), e.v("gt"), simple(L, "string")))),
        ),
        ("none", e.seq()),
    )


def between_case(L, ctx, path, scope, simple_):
    """`simple_`: the dialect's `simple` (a non-custom type)."""
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "bx", e.fld(v, "e"), "Between expr"),
        sub(L, ctx, path, scope, "bl", e.fld(v, "low"), "Between low"),
        sub(L, ctx, path, scope, "bh", e.fld(v, "high"), "Between high"),
        L.drop(L.call("check_general_same", e.tup(ctx, path, e.fld(e.v("bx"), "type"), e.fld(e.v("bl"), "type")))),
        L.drop(L.call("check_general_same", e.tup(ctx, path, e.fld(e.v("bx"), "type"), e.fld(e.v("bh"), "type")))),
        ts(L, e.v("out"), e.fld(e.v("bx"), "sql")),
        L.if_(e.fld(v, "negated"), ts(L, e.v("out"), "not")),
        ts(L, e.v("out"), "between"),
        ts(L, e.v("out"), e.fld(e.v("bl"), "sql")),
        ts(L, e.v("out"), "and"),
        ts(L, e.v("out"), e.fld(e.v("bh"), "sql")),
        L.ret(
            built(
                L,
                one_bt(
                    L,
                    simple_(
                        L,
                        "bool",
                        any_opt(L, e.fld(e.v("bx"), "type"), e.fld(e.v("bl"), "type"), e.fld(e.v("bh"), "type")),
                    ),
                ),
                text(L, e.v("out")),
            )
        ),
    )


def case_case(L, ctx, path, scope):
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        ts(L, e.v("out"), "case"),
        e.let(
            "op_type",
            L.match(
                e.fld(v, "operand"),
                "opnd",
                [
                    (
                        "some",
                        L.val(
                            e.let("ob", build(L, ctx, pp(L, path, "Case operand"), scope, e.v("opnd"))),
                            ts(L, e.v("out"), e.fld(e.v("ob"), "sql")),
                            L.some(("list", "bt"), e.fld(e.v("ob"), "type")),
                        ),
                    ),
                    ("none", L.none(("list", "bt"))),
                ],
            ),
        ),
        L.cell("res_type", L.none(("list", "bt"))),
        L.cell("i", L.int_(0)),
        L.each(
            e.fld(v, "conditions"),
            "br",
            ts(L, e.v("out"), "when"),
            e.let("cpath", pp(L, path, "Case condition ", L.to_s(L.cv("i")))),
            e.let("cb", build(L, ctx, e.v("cpath"), scope, e.fld(e.v("br"), "cond"))),
            e.match_of(
                e.v("op_type"),
                "opt_t",
                None,
                (
                    "some",
                    L.drop(
                        L.call("check_general_same", e.tup(ctx, e.v("cpath"), e.v("opt_t"), e.fld(e.v("cb"), "type")))
                    ),
                ),
                ("none", L.call("check_bool", e.tup(ctx, e.v("cpath"), e.fld(e.v("cb"), "type")))),
            ),
            ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
            ts(L, e.v("out"), "then"),
            e.let("rpath", pp(L, path, "Case result ", L.to_s(L.cv("i")))),
            e.let("rb", build(L, ctx, e.v("rpath"), scope, e.fld(e.v("br"), "res"))),
            L.cset(
                "res_type",
                L.some(
                    ("list", "bt"),
                    L.match(
                        L.cv("res_type"),
                        "prt",
                        [
                            (
                                "some",
                                L.call(
                                    "check_general_same",
                                    e.tup(ctx, e.v("rpath"), e.v("prt"), e.fld(e.v("rb"), "type")),
                                ),
                            ),
                            ("none", e.fld(e.v("rb"), "type")),
                        ],
                    ),
                ),
            ),
            ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        e.match_of(
            e.fld(v, "else_"),
            "els",
            e.seq(),
            (
                "some",
                e.seq(
                    ts(L, e.v("out"), "else"),
                    e.let("eb", build(L, ctx, pp(L, path, "Case else"), scope, e.v("els"))),
                    L.cset(
                        "res_type",
                        L.some(
                            ("list", "bt"),
                            L.match(
                                L.cv("res_type"),
                                "prt",
                                [
                                    (
                                        "some",
                                        L.call(
                                            "check_general_same",
                                            e.tup(ctx, pp(L, path, "Case else"), e.v("prt"), e.fld(e.v("eb"), "type")),
                                        ),
                                    ),
                                    ("none", e.fld(e.v("eb"), "type")),
                                ],
                            ),
                        ),
                    ),
                    ts(L, e.v("out"), e.fld(e.v("eb"), "sql")),
                ),
            ),
        ),
        ts(L, e.v("out"), "end"),
        e.match_of(
            L.cv("res_type"),
            "rt",
            None,
            ("some", L.ret(built(L, e.v("rt"), text(L, e.v("out"))))),
            (
                "none",
                e.seq(
                    cerr(L, path, "Case must have at least one branch"),
                    L.ret(built(L, L.new_list("bt"), text(L, e.v("out")))),
                ),
            ),
        ),
    )


def paren_case(L, ctx, path, scope):
    e = L.e
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "pb", e.v("v"), "Paren"),
        ts(L, e.v("out"), "("),
        ts(L, e.v("out"), e.fld(e.v("pb"), "sql")),
        ts(L, e.v("out"), ")"),
        L.ret(built(L, e.fld(e.v("pb"), "type"), text(L, e.v("out")))),
    )


def quote_str(L, x):
    e = L.e
    return L.cat("'", L.call("str_replace", e.tup(x, L.s("'"), L.s("''"))), "'")


def frame_bound_build(L):
    e = L.e
    return [
        L.ret(
            L.match(
                L.a(3),
                "fb",
                [
                    ("unbounded_preceding", L.s("unbounded preceding")),
                    ("preceding", L.cat(e.fld(build(L, L.a(0), L.a(1), L.a(2), e.v("fb")), "sql"), " preceding")),
                    ("current_row", L.s("current row")),
                    ("following", L.cat(e.fld(build(L, L.a(0), L.a(1), L.a(2), e.v("fb")), "sql"), " following")),
                    ("unbounded_following", L.s("unbounded following")),
                ],
            )
        )
    ]


def window_frame_build(L, ctx, path, scope):
    e = L.e
    fr = L.a(3)
    return [
        e.let("out", tok(L)),
        ts(
            L,
            e.v("out"),
            L.match(
                e.fld(fr, "type"), "_", [("rows", L.s("rows")), ("range", L.s("range")), ("groups", L.s("groups"))]
            ),
        ),
        e.let("start", L.call("frame_bound_build", e.tup(ctx, pp(L, path, "Start"), scope, e.fld(fr, "start")))),
        e.match_of(
            e.fld(fr, "end"),
            "fe",
            None,
            (
                "some",
                e.seq(
                    ts(L, e.v("out"), "between"),
                    ts(L, e.v("out"), e.v("start")),
                    ts(L, e.v("out"), "and"),
                    ts(L, e.v("out"), L.call("frame_bound_build", e.tup(ctx, pp(L, path, "End"), scope, e.v("fe")))),
                ),
            ),
            ("none", ts(L, e.v("out"), e.v("start"))),
        ),
        e.match_of(
            e.fld(fr, "exclude"),
            "fx",
            e.seq(),
            (
                "some",
                e.seq(
                    ts(L, e.v("out"), "exclude"),
                    ts(
                        L,
                        e.v("out"),
                        L.match(
                            e.v("fx"),
                            "_",
                            [
                                ("current_row", L.s("current row")),
                                ("group", L.s("group")),
                                ("ties", L.s("ties")),
                                ("no_others", L.s("no others")),
                            ],
                        ),
                    ),
                ),
            ),
        ),
        L.ret(text(L, e.v("out"))),
    ]


def mkexpr(L, tag, payload=None):
    return L.new("expr", p("view", L.var("expr_view", tag, payload)))


def call_of(L, name, args, compute, distinct=None):
    return mkexpr(
        L,
        "call",
        L.mk(
            "e_call",
            p("func", name),
            p("args", args),
            p("compute_type", L.up(compute, "compute_type")),
            p("filter", L.none("expr")),
            p("distinct", distinct if distinct is not None else L.false()),
            p("order_by", L.new_list("order_by")),
        ),
    )


def first_type(L, cargs):
    """`args.first().and_then(|a| a.0.first())`'s type, or return the empty type."""
    e = L.e
    return [
        L.if_(L.eq(L.len_(cargs), L.int_(0)), L.ret(L.new_list("bt"))),
        L.if_(L.eq(L.len_(L.get(cargs, L.int_(0))), L.int_(0)), L.ret(L.new_list("bt"))),
        e.let("t", e.fld(L.get(L.get(cargs, L.int_(0)), L.int_(0)), "type")),
    ]


def ct(L, name, fields, body):
    L.obj("ct_" + name, fields, getters=False)
    L.impl_iface("ct_" + name, "compute_type", [("compute", body)])


def scalar_arg(L, cargs, then):
    """The first argument's scalar type as `t`, or return the empty type."""
    e = L.e
    return [
        L.if_(L.eq(L.len_(cargs), L.int_(0)), L.ret(L.new_list("bt"))),
        e.match_of(
            L.call("assert_scalar", e.tup(L.g(L.a(0), "errs"), L.a(1), L.get(cargs, L.int_(0)))),
            "t",
            None,
            ("none", L.ret(L.new_list("bt"))),
            ("some", e.seq(*then())),
        ),
    ]


def ct_new(L, name, *pairs):
    e = L.e
    return L.new("ct_" + name, *(pairs or [p("x", e.tup())]))


def param_case(L, ctx, path, scope, marker):
    """`marker()`: the SQL of the parameter (over the lets `t`, its type, and `n`, its 1-based number)."""
    e, mb = L.e, L.mb
    v = e.v("v")
    return e.seq(
        e.let("ppath", pp(L, path, "Param (", e.fld(v, "name"), ")")),
        e.let("t", e.fld(v, "type")),
        e.let("ai", L.g(ctx, "arg_index")),
        L.cell("i", L.int_(0)),
        L.ifel(
            e.call_m(e.v("ai"), "has", e.fld(v, "name")),
            [
                L.cset("i", mb.as_(e.call_m(e.v("ai"), "get", e.fld(v, "name")), mb.types_int())),
                e.let("prev_t", e.fld(L.get(L.g(ctx, "args"), L.cv("i")), "type")),
                L.if_(
                    L.not_(L.call("type_eq", e.tup(e.v("t"), e.v("prev_t")))),
                    cerr(
                        L,
                        e.v("ppath"),
                        "Parameter ",
                        e.fld(v, "name"),
                        " specified with multiple types: ",
                        L.call("type_debug", e.v("t")),
                        ", ",
                        L.call("type_debug", e.v("prev_t")),
                    ),
                ),
            ],
            [
                L.cset("i", L.len_(L.g(ctx, "args"))),
                e.call_m(e.v("ai"), "put", e.tup(e.fld(v, "name"), mb.as_(L.cv("i"), L.TL("int_box")))),
                L.push(L.g(ctx, "args"), v),
            ],
        ),
        e.let("n", L.to_s(L.add(L.cv("i"), L.int_(1)))),
        L.ret(
            built(
                L,
                L.new_list(
                    "bt",
                    L.mk(
                        "bt",
                        p("binding", L.mk("binding", p("id", e.fld(v, "name")), p("table_id", L.s("")))),
                        p("type", e.v("t")),
                    ),
                ),
                marker(),
            )
        ),
    )


def outer_rev(L, ctx, name, *stmts):
    """A loop over the context's outer scopes, innermost first, each bound as `name`, running `stmts`."""
    e = L.e
    return L.range_(
        L.g(ctx, "outer_len"),
        name + "j",
        e.let(name, L.get(L.g(ctx, "outer"), L.sub(L.sub(L.g(ctx, "outer_len"), L.int_(1)), e.v(name + "j")))),
        *stmts,
    )


def field_case(L, ctx, path, scope, qualified):
    """`qualified(v)`: the statements writing the table-qualified field `v` to `out`."""
    e = L.e
    v = e.v("v")
    b = L.mk("binding", p("id", e.fld(v, "field_id")), p("table_id", e.fld(v, "table_id")))

    return e.seq(
        e.let("name", b),
        L.cell("found", L.call("scope_get", e.tup(scope, e.v("name")))),
        L.if_(
            L.not_(L.is_some(L.cv("found"))),
            e.mb.labeled(
                "os",
                outer_rev(
                    L,
                    ctx,
                    "osc",
                    e.match_of(
                        L.call("scope_get", e.tup(e.v("osc"), e.v("name"))),
                        "ot",
                        None,
                        ("some", e.seq(L.cset("found", L.some("type", e.v("ot"))), e.mb.return_label("os"))),
                        ("none", e.seq()),
                    ),
                ),
            ),
        ),
        e.let(
            "t",
            L.match(
                L.cv("found"),
                "ft",
                [
                    ("some", e.v("ft")),
                    (
                        "none",
                        L.val(
                            L.if_(
                                L.not_(L.eq(e.fld(v, "table_id"), L.s(""))),
                                e.let("avail", L.new_list("str")),
                                L.each(
                                    L.g(scope, "entries"),
                                    "se",
                                    L.push(
                                        e.v("avail"),
                                        L.cond(
                                            L.eq(e.fld(e.v("se"), "binding", "table_id"), L.s("")),
                                            e.fld(e.v("se"), "binding", "id"),
                                            L.cat(
                                                e.fld(e.v("se"), "binding", "table_id"),
                                                ".",
                                                e.fld(e.v("se"), "binding", "id"),
                                            ),
                                        ),
                                    ),
                                ),
                                e.let("sorted", L.call("strs_sorted", e.v("avail"))),
                                e.let("quoted", L.new_list("str")),
                                L.each(e.v("sorted"), "sx", L.push(e.v("quoted"), L.call("str_debug", e.v("sx")))),
                                cerr(
                                    L,
                                    path,
                                    "Expression references ",
                                    field_ref_debug(L, v),
                                    " but this field isn't available here (available fields: [",
                                    L.join(e.v("quoted"), ", "),
                                    "])",
                                ),
                                L.ret(empty_built(L)),
                            ),
                            e.let("found_list", L.new_list("type")),
                            L.each(
                                L.g(scope, "entries"),
                                "se",
                                L.if_(
                                    L.eq(e.fld(e.v("se"), "binding", "id"), e.fld(v, "field_id")),
                                    L.push(e.v("found_list"), e.fld(e.v("se"), "type")),
                                ),
                            ),
                            L.if_(
                                L.eq(L.len_(e.v("found_list")), L.int_(0)),
                                e.mb.labeled(
                                    "os2",
                                    outer_rev(
                                        L,
                                        ctx,
                                        "osc2",
                                        L.each(
                                            L.g(e.v("osc2"), "entries"),
                                            "se",
                                            L.if_(
                                                L.eq(e.fld(e.v("se"), "binding", "id"), e.fld(v, "field_id")),
                                                L.push(e.v("found_list"), e.fld(e.v("se"), "type")),
                                            ),
                                        ),
                                        L.if_(L.lt(L.int_(0), L.len_(e.v("found_list"))), e.mb.return_label("os2")),
                                    ),
                                ),
                            ),
                            L.if_(
                                L.lt(L.int_(1), L.len_(e.v("found_list"))),
                                cerr(
                                    L,
                                    path,
                                    "Field ",
                                    L.call("str_debug", e.fld(v, "field_id")),
                                    " is ambiguous (found in multiple tables)",
                                ),
                                L.ret(empty_built(L)),
                            ),
                            L.if_(
                                L.eq(L.len_(e.v("found_list")), L.int_(0)),
                                cerr(
                                    L,
                                    path,
                                    "Field ",
                                    L.call("str_debug", e.fld(v, "field_id")),
                                    " not found in any table",
                                ),
                                L.ret(empty_built(L)),
                            ),
                            L.get(e.v("found_list"), L.int_(0)),
                        ),
                    ),
                ],
            ),
        ),
        e.let("out", tok(L)),
        L.ifel(
            L.eq(e.fld(v, "table_id"), L.s("")),
            [tid(L, e.v("out"), e.fld(v, "field_id"))],
            qualified(v),
        ),
        L.ret(
            built(L, L.new_list("bt", L.mk("bt", p("binding", e.v("name")), p("type", e.v("t")))), text(L, e.v("out")))
        ),
    )


def field_sql(L, ctx, v, has_info):
    """The SQL name of the field `v` (of the let `real_table`), `has_info` whether its table is known."""
    e = L.e
    return e.let(
        "sql_field",
        L.cond(
            has_info,
            L.match(
                L.call(
                    "table_info_field",
                    e.tup(e.call_m(L.g(ctx, "tables"), "get", e.v("real_table")), e.fld(v, "field_id")),
                ),
                "fi",
                [("some", e.fld(e.v("fi"), "sql_name")), ("none", e.fld(v, "field_id"))],
            ),
            e.fld(v, "field_id"),
        ),
    )


def cast_case(L, ctx, path, scope, open_, sep, type_sql):
    """The SQL `<open_> <e> <sep> <type_sql(v)> )`."""
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "cb", e.fld(v, "e"), "Cast"),
        e.let("got", L.call("assert_scalar", e.tup(L.g(ctx, "errs"), pp(L, path, "Cast"), e.fld(e.v("cb"), "type")))),
        ts(L, e.v("out"), open_),
        ts(L, e.v("out"), e.fld(e.v("cb"), "sql")),
        ts(L, e.v("out"), sep),
        ts(L, e.v("out"), type_sql(v)),
        ts(L, e.v("out"), ")"),
        e.let("ct", e.fld(v, "type")),
        L.ret(
            built(
                L,
                one_bt(
                    L,
                    L.with_flag(
                        e.v("ct"),
                        "opt",
                        L.or_(
                            e.fld(e.v("ct"), "opt"),
                            L.match(e.v("got"), "g", [("some", e.fld(e.v("g"), "opt")), ("none", L.false())]),
                        ),
                    ),
                ),
                text(L, e.v("out")),
            )
        ),
    )


def like_case(L, ctx, path, scope, flag):
    """`flag`: the `e_like` bool field (and its operator) replacing `like`."""
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        sub(L, ctx, path, scope, "lx", e.fld(v, "expr"), "Like expr"),
        sub(L, ctx, path, scope, "lp", e.fld(v, "pattern"), "Like pattern"),
        check_str(L, ctx, path, scope, e.fld(e.v("lx"), "type"), "Like expr"),
        check_str(L, ctx, path, scope, e.fld(e.v("lp"), "type"), "Like pattern"),
        L.cell("aopt", any_opt(L, e.fld(e.v("lx"), "type"), e.fld(e.v("lp"), "type"))),
        ts(L, e.v("out"), e.fld(e.v("lx"), "sql")),
        ts(L, e.v("out"), L.cond(e.fld(v, flag), L.s(flag), L.s("like"))),
        ts(L, e.v("out"), e.fld(e.v("lp"), "sql")),
        e.match_of(
            e.fld(v, "escape"),
            "esc",
            e.seq(),
            (
                "some",
                e.seq(
                    e.let("le", build(L, ctx, pp(L, path, "Like escape"), scope, e.v("esc"))),
                    check_str(L, ctx, path, scope, e.fld(e.v("le"), "type"), "Like escape"),
                    L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, e.fld(e.v("le"), "type")))),
                    ts(L, e.v("out"), "escape"),
                    ts(L, e.v("out"), e.fld(e.v("le"), "sql")),
                ),
            ),
        ),
        L.ret(built(L, one_bt(L, simple(L, "bool", L.cv("aopt"))), text(L, e.v("out")))),
    )


def prefix_case(L, ctx, path, scope, seg):
    """`seg(v)`: the operand's path segment."""
    e = L.e
    v = e.v("v")
    return e.seq(
        e.let("out", tok(L)),
        ts(L, e.v("out"), L.match(e.fld(v, "op"), "_", [(t, L.s(tk)) for t, _, tk in PREFIX_OPS])),
        sub(L, ctx, path, scope, "rb", e.fld(v, "right"), seg(v)),
        L.if_(L.is_tag(e.fld(v, "op"), ["not"]), L.call("check_bool", e.tup(ctx, path, e.fld(e.v("rb"), "type")))),
        ts(L, e.v("out"), e.fld(e.v("rb"), "sql")),
        L.ret(built(L, e.fld(e.v("rb"), "type"), text(L, e.v("out")))),
    )


def in_array_check(L, ctx, path):
    """`in` over an array: the element types `rt` of the array operand `rb` checked against `lb`'s."""
    e = L.e
    return [
        e.let("rt", L.new_list("bt")),
        L.each(
            e.fld(e.v("rb"), "type"),
            "x",
            L.push(
                e.v("rt"),
                L.mk(
                    "bt",
                    p("binding", e.fld(e.v("x"), "binding")),
                    p("type", L.with_flag(e.fld(e.v("x"), "type"), "arr", L.false())),
                ),
            ),
        ),
        L.if_(
            L.and_(
                L.lt(L.int_(0), L.len_(e.fld(e.v("lb"), "type"))),
                L.lt(L.int_(0), L.len_(e.v("rt"))),
            ),
            L.drop(L.call("check_general_same", e.tup(ctx, path, e.fld(e.v("lb"), "type"), e.v("rt")))),
        ),
    ]


def in_set_check(L, ctx, path, mismatch):
    """`in` over a list/subquery: `rb`'s types (`rt_`) checked against `lb`'s (`lt_`) whole or per row; `mismatch()` the
    error otherwise."""
    e, mb = L.e, L.mb
    return [
        e.let("lt_", e.fld(e.v("lb"), "type")),
        e.let("rt_", e.fld(e.v("rb"), "type")),
        L.if_(
            L.and_(L.lt(L.int_(0), L.len_(e.v("lt_"))), L.lt(L.int_(0), L.len_(e.v("rt_")))),
            L.ifel(
                L.eq(L.len_(e.v("rt_")), L.len_(e.v("lt_"))),
                [L.drop(L.call("check_general_same", e.tup(ctx, path, e.v("lt_"), e.v("rt_"))))],
                [
                    L.ifel(
                        L.eq(mb.operator_mod(L.len_(e.v("rt_")), L.len_(e.v("lt_"))), L.int_(0)),
                        [
                            L.range_(
                                mb.operator_div(L.len_(e.v("rt_")), L.len_(e.v("lt_"))),
                                "si",
                                e.let("subr", L.new_list("bt")),
                                L.range_(
                                    L.len_(e.v("lt_")),
                                    "sj",
                                    L.push(
                                        e.v("subr"),
                                        L.get(
                                            e.v("rt_"),
                                            L.add(mb.operator_mul(e.v("si"), L.len_(e.v("lt_"))), e.v("sj")),
                                        ),
                                    ),
                                ),
                                L.drop(
                                    L.call(
                                        "check_general_same",
                                        e.tup(
                                            ctx,
                                            pp(L, path, "Right set element ", L.to_s(e.v("si"))),
                                            e.v("lt_"),
                                            e.v("subr"),
                                        ),
                                    )
                                ),
                            )
                        ],
                        [mismatch()],
                    )
                ],
            ),
        ),
    ]


def chain_body(L, ctx, path, scope, v, simple_, wrap):
    """An and/or chain `v`'s elements joined by the let `token` (`wrap(x, b)`: the SQL of the element `x` built as
    `b`), typed an optional-if-any bool."""
    e = L.e
    return [
        e.let("out", tok(L)),
        L.cell("aopt", L.false()),
        L.cell("i", L.int_(0)),
        L.each(
            e.fld(v, "exprs"),
            "cx",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), e.v("token"))),
            e.let("cpath", pp(L, path, "Chain element ", L.to_s(L.cv("i")))),
            e.let("cb", build(L, ctx, e.v("cpath"), scope, e.v("cx"))),
            L.call("check_bool", e.tup(ctx, e.v("cpath"), e.fld(e.v("cb"), "type"))),
            ts(L, e.v("out"), wrap(e.v("cx"), e.v("cb"))),
            L.cset("aopt", L.or_(L.cv("aopt"), any_opt(L, e.fld(e.v("cb"), "type")))),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        L.ret(built(L, one_bt(L, simple_(L, "bool", L.cv("aopt"))), text(L, e.v("out")))),
    ]


def row_body(L, ctx, path, scope, v):
    """The row (list) `v`: `( <el>, ... )` typed the concatenation of its elements' types."""
    e = L.e
    return [
        e.let("out", tok(L)),
        ts(L, e.v("out"), "("),
        e.let("types", L.new_list("bt")),
        L.cell("i", L.int_(0)),
        L.each(
            v,
            "el",
            L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, e.v("out"), ",")),
            L.if_(L.is_tag(e.v("parent"), ["in_list"]), L.m(ctx, "set_parent", L.var("parent", "comparison"))),
            e.let("b", build(L, ctx, path, scope, e.v("el"))),
            ts(L, e.v("out"), e.fld(e.v("b"), "sql")),
            L.each(e.fld(e.v("b"), "type"), "x", L.push(e.v("types"), e.v("x"))),
            L.cset("i", L.add(L.cv("i"), L.int_(1))),
        ),
        ts(L, e.v("out"), ")"),
        L.ret(built(L, e.v("types"), text(L, e.v("out")))),
    ]


def window_spec_body(L, ctx, path, scope, sp, order_into):
    """A window spec `sp`'s `partition by`, `order by` (`order_into(t, list_, seg)`) and frame SQL into `out`, the cell
    `first` whether nothing was written yet."""
    e = L.e
    return [
        L.if_(
            L.lt(L.int_(0), L.len_(e.fld(sp, "partition_by"))),
            ts(L, e.v("out"), "partition by"),
            L.cell("pi", L.int_(0)),
            L.each(
                e.fld(sp, "partition_by"),
                "pb",
                L.if_(L.lt(L.int_(0), L.cv("pi")), ts(L, e.v("out"), ",")),
                e.let("pbb", build(L, ctx, pp(L, path, "Partition by ", L.to_s(L.cv("pi"))), scope, e.v("pb"))),
                ts(L, e.v("out"), e.fld(e.v("pbb"), "sql")),
                L.cset("pi", L.add(L.cv("pi"), L.int_(1))),
            ),
            L.cset("first", L.false()),
        ),
        L.if_(
            L.lt(L.int_(0), L.len_(e.fld(sp, "order_by"))),
            L.if_(L.not_(L.cv("first")), ts(L, e.v("out"), " ")),
            ts(L, e.v("out"), "order by"),
            order_into(e.v("out"), e.fld(sp, "order_by"), "Order by "),
            L.cset("first", L.false()),
        ),
        e.match_of(
            e.fld(sp, "frame"),
            "fr",
            e.seq(),
            (
                "some",
                e.seq(
                    L.if_(L.not_(L.cv("first")), ts(L, e.v("out"), " ")),
                    ts(L, e.v("out"), L.call("window_frame_build", e.tup(ctx, pp(L, path, "Frame"), scope, e.v("fr")))),
                ),
            ),
        ),
    ]
