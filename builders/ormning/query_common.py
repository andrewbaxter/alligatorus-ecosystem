"""Shared query-part builders of the good-ormning ports (sqlite, pg, mariadb): the clause and query builders the
dialects' `query/*.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import p
from .common import contains, text, tid, tok, ts
from .expr_common import build, built, empty_binding, empty_built, pp


def cerr(L, c, pth, *msg):
    return L.cerr_ctx(c, pth, *msg)


def table_ref_debug(L, x):
    return L.cat("TableRef(", L.call("str_debug", x), ")")


def binding_of_ref(L, f):
    e = L.e
    return L.mk("binding", p("id", e.fld(f, "field_id")), p("table_id", e.fld(f, "table_id")))


def returning_values(L):
    e = L.e
    c, pth, scope, out, outputs, rc = [L.a(i) for i in range(6)]
    return [
        e.let("fields", L.new_list("bt")),
        L.cell("i", L.int_(0)),
        L.each(
            outputs,
            "r",
            e.mb.labeled(
                "ro",
                e.seq(
                    L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, out, ",")),
                    e.let("rpath", pp(L, pth, "Returning ", L.to_s(L.cv("i")))),
                    L.cset("i", L.add(L.cv("i"), L.int_(1))),
                    *returning_one(L, c, scope, out, lambda: L.g(c, "errs"), lambda: binding_of_ref(L, e.v("fv"))),
                ),
            ),
        ),
        returning_count_check(L, rc, partial(cerr, L, c, pth)),
        L.ret(e.v("fields")),
    ]


def lookup_table(L, c, table_id):
    e = L.e
    return e.call_m(L.g(c, "tables"), "get", table_id)


def has_table(L, c, table_id):
    e = L.e
    return e.call_m(L.g(c, "tables"), "has", table_id)


def field_info_of(L, c, f):
    """The field info of the field ref `f` in the context's tables, an option."""
    e = L.e
    return L.cond(
        has_table(L, c, e.fld(f, "table_id")),
        L.call("table_info_field", e.tup(lookup_table(L, c, e.fld(f, "table_id")), e.fld(f, "field_id"))),
        L.none("field_info"),
    )


def table_fields(L, info):
    e = L.e
    return L.val(
        e.let("tfs", L.new_list("bt")),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.push(
                e.v("tfs"),
                L.mk(
                    "bt",
                    p(
                        "binding",
                        L.mk("binding", p("id", e.fld(e.v("tf"), "field_id")), p("table_id", e.v("tkey"))),
                    ),
                    p("type", e.fld(e.v("tf"), "type")),
                ),
            ),
        ),
        e.v("tfs"),
    )


def unknown_table(L, kind):
    return L.if_(
        L.not_(has_table(L, L.a(1), L.g(L.a(0), "get_table"))),
        cerr(L, L.a(1), L.a(2), "Unknown table ", table_ref_debug(L, L.g(L.a(0), "get_table")), " for " + kind),
        L.ret(empty_built(L)),
    )


def aliased_scope(L, q, c):
    e = L.e
    return [
        e.let("info", lookup_table(L, c, L.g(q, "get_table"))),
        e.let("scope", L.call("scope_new")),
        L.each(
            L.g(e.v("info"), "fields"),
            "tf",
            L.call(
                "scope_put",
                e.tup(
                    e.v("scope"),
                    L.mk(
                        "binding",
                        p("id", e.fld(e.v("tf"), "field_id")),
                        p(
                            "table_id",
                            L.match(L.g(q, "get_alias"), "al", [("some", e.v("al")), ("none", L.g(q, "get_table"))]),
                        ),
                    ),
                    e.fld(e.v("tf"), "type"),
                ),
            ),
        ),
        e.match_of(
            L.g(q, "get_alias"),
            "al",
            e.seq(),
            ("some", e.call_m(L.g(c, "table_aliases"), "put", e.tup(e.v("al"), L.g(q, "get_table")))),
        ),
    ]


def extra_sources(L, q, c, pth, field, seg):
    e = L.e
    return [
        e.let("extra_sqls", L.new_list("str")),
        L.cell("xi", L.int_(0)),
        L.each(
            L.g(q, "get_" + field),
            "xs",
            e.let("xb", L.call("named_source_build", e.tup(c, pp(L, pth, seg, L.to_s(L.cv("xi"))), e.v("xs")))),
            L.cset("xi", L.add(L.cv("xi"), L.int_(1))),
            L.each(
                e.fld(e.v("xb"), "type"),
                "sf",
                L.call("scope_put", e.tup(e.v("scope"), e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type"))),
            ),
            L.push(e.v("extra_sqls"), e.fld(e.v("xb"), "sql")),
        ),
    ]


def setter(L, obj, name, field, spec, wrap=None):
    e, mb = L.e, L.mb
    L.method(obj, name, spec, None, lambda: [mb.set(L.inner(field), wrap(e.v("arg")) if wrap else e.v("arg"))])


def pusher(L, obj, name, field, spec, wrap=None):
    e = L.e
    L.method(obj, name, spec, None, lambda: [L.push(L.inner(field), wrap(e.v("arg")) if wrap else e.v("arg"))])


def returning(L, x, rename):
    return L.mk("returning", p("e", x), p("rename", rename))


def returning_field(L, f):
    return returning(L, L.call("e_field", f), L.some("str", L.g(f, "id")))


def add_returns(L, obj, field="returning"):
    e = L.e
    pusher(L, obj, "return_", field, "expr", lambda x: returning(L, x, L.none("str")))
    pusher(L, obj, "return_field", field, "field", lambda f: returning_field(L, f))
    L.method(
        obj,
        "return_fields",
        ("list", "field"),
        None,
        lambda: [L.each(e.v("arg"), "f", L.push(L.inner(field), returning_field(L, e.v("f"))))],
    )
    L.method(
        obj,
        "return_named",
        ("tup", "str", "expr"),
        None,
        lambda: [L.push(L.inner(field), returning(L, L.a(1), L.some("str", L.a(0))))],
    )
    L.method(
        obj,
        "returns",
        ("list", "returning"),
        None,
        lambda: [L.each(e.v("arg"), "r", L.push(L.inner(field), e.v("r")))],
    )


def field_refs(L, list_):
    e = L.e
    return L.val(
        e.let("frs", L.new_list("field_ref")),
        L.each(list_, "frf", L.push(e.v("frs"), L.call("field_to_ref", e.v("frf")))),
        e.v("frs"),
    )


def set_pairs(L, list_):
    e = L.e
    return L.val(
        e.let("sps", L.new_list("set_pair")),
        L.each(
            list_,
            "spx",
            L.push(
                e.v("sps"),
                L.mk(
                    "set_pair",
                    p("field", L.call("field_to_ref", L.at(e.v("spx"), 0))),
                    p("value", L.at(e.v("spx"), 1)),
                ),
            ),
        ),
        e.v("sps"),
    )


def dup_check(L, kind, pair_key):
    """`pair_key`: the field getter of a set pair's field id."""
    e = L.e
    return [
        e.let("seen", L.new_list("str")),
        L.each(
            L.a(1),
            "pv",
            e.let("fid", L.g(L.at(e.v("pv"), 0), pair_key)),
            L.if_(
                contains(L, e.v("seen"), lambda x: x, e.v("fid")),
                L.panic("Duplicate field ", L.call("str_debug", e.v("fid")), " in " + kind),
            ),
            L.push(e.v("seen"), e.v("fid")),
        ),
    ]


def build_query(L):
    e = L.e
    q = L.a(1)
    return [
        *query_head(L, q),
        e.let("returns", L.new_list("column")),
        e.let(
            "single",
            L.and_(L.eq(L.len_(e.fld(e.v("res"), "type")), L.int_(1)), L.not_(L.is_some(e.fld(q, "res_name")))),
        ),
        L.cell("i", L.int_(0)),
        L.each(
            e.fld(e.v("res"), "type"),
            "rt",
            e.mb.labeled(
                "rl",
                e.seq(
                    e.let("ri", L.cv("i")),
                    L.cset("i", L.add(L.cv("i"), L.int_(1))),
                    *column_checks(L, "errs"),
                ),
            ),
        ),
        query_errs(L, "errs"),
        L.ret(
            L.var(
                "query_res",
                "ok",
                L.mk(
                    "query_out",
                    p("name", e.fld(q, "name")),
                    p("sql", e.fld(e.v("res"), "sql")),
                    p("args", L.g(e.v("qc"), "args")),
                    p("returns", e.v("returns")),
                    p("res_count", e.fld(q, "res_count")),
                    p("res_name", e.fld(q, "res_name")),
                ),
            )
        ),
    ]


def new_defaulted(L, obj, src, fields):
    """`obj`'s constructor over `fields` ((name, default) pairs, in order): `"src"` is `src`, `"false"` false,
    `("list", spec)` an empty list, `("opt", spec)` none."""

    def value(d):
        if d == "src":
            return src
        if d == "false":
            return L.false()
        kind, spec = d
        return L.new_list(spec) if kind == "list" else L.none(spec)

    return L.new(obj, *[p(n, value(d)) for n, d in fields])


def checked_bool_clause(L, lets, out, c, pth, clause, seg, x, scope):
    """`<clause> <x>` when the optional `x` is set, `x` checked to be a bool; `lets`: the let names of `x`, its path and
    its build."""
    e = L.e
    x_name, path_name, built_name = lets
    return e.match_of(
        x,
        x_name,
        e.seq(),
        (
            "some",
            e.seq(
                ts(L, out, clause),
                e.let(path_name, pp(L, pth, seg)),
                e.let(built_name, build(L, c, e.v(path_name), scope, e.v(x_name))),
                L.call("check_bool", e.tup(c, e.v(path_name), e.fld(e.v(built_name), "type"))),
                ts(L, out, e.fld(e.v(built_name), "sql")),
            ),
        ),
    )


def where_clause(L, out, c, pth, where, scope):
    return checked_bool_clause(L, ("wh", "wpath", "wb"), out, c, pth, "where", "Where", where, scope)


def order_clause(L, out, c, pth, orders, scope, seg):
    e = L.e
    return L.if_(
        L.lt(L.int_(0), L.len_(orders)),
        ts(L, out, "order by"),
        L.cell("oi", L.int_(0)),
        L.each(
            orders,
            "ob",
            L.if_(L.lt(L.int_(0), L.cv("oi")), ts(L, out, ",")),
            e.let("obb", L.build(c, pp(L, pth, seg, L.to_s(L.cv("oi"))), scope, e.fld(e.v("ob"), "expr"))),
            L.cset("oi", L.add(L.cv("oi"), L.int_(1))),
            ts(L, out, e.fld(e.v("obb"), "sql")),
            ts(L, out, L.call("order_sql", e.fld(e.v("ob"), "order"))),
        ),
    )


def extra_sql_list(L, kw, counter):
    """`<kw> <sql>, ...` of the extra sources' SQL (the let `extra_sqls`) into `out`."""
    e = L.e
    return [
        ts(L, e.v("out"), kw),
        L.cell(counter, L.int_(0)),
        L.each(
            e.v("extra_sqls"),
            "xsql",
            L.if_(L.lt(L.int_(0), L.cv(counter)), ts(L, e.v("out"), ",")),
            L.cset(counter, L.add(L.cv(counter), L.int_(1))),
            ts(L, e.v("out"), e.v("xsql")),
        ),
    ]


def table_alias(L, q):
    """`as <alias>` of the statement `q`'s table into `out`."""
    e = L.e
    return e.match_of(
        L.g(q, "get_alias"), "al", e.seq(), ("some", e.seq(ts(L, e.v("out"), "as"), tid(L, e.v("out"), e.v("al"))))
    )


def returning_tail(L, q, c, pth, rc):
    """The statement `q`'s `returning` clause into `out`, and the built statement."""
    e = L.e
    return [
        e.let(
            "out_type",
            L.call("returning_build", e.tup(c, pth, e.v("scope"), e.v("out"), L.g(q, "get_returning"), rc)),
        ),
        L.ret(built(L, e.v("out_type"), text(L, e.v("out")))),
    ]


def update_build(L, after_table, where):
    """The crate's `Update::build`; `after_table(q)`: statements after the table (and alias), `where(out, c, pth,
    where_, scope)`: the `where` clause."""
    e = L.e
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
    return [
        unknown_table(L, "update"),
        *aliased_scope(L, q, c),
        *extra_sources(L, q, c, pth, "from", "From "),
        e.let("out", tok(L)),
        ts(L, e.v("out"), "update"),
        tid(L, e.v("out"), L.g(e.v("info"), "sql_name")),
        table_alias(L, q),
        *after_table(q),
        L.call("set_build", e.tup(c, pth, e.v("scope"), e.v("out"), L.g(q, "get_values"))),
        L.if_(L.lt(L.int_(0), L.len_(e.v("extra_sqls"))), *extra_sql_list(L, "from", "fi")),
        where(e.v("out"), c, pth, L.g(q, "get_where_"), e.v("scope")),
        *returning_tail(L, q, c, pth, rc),
    ]


def delete_build(L, after_table, using, where):
    """The crate's `Delete::build`; `after_table(q)` as in `update_build`, `using(c, pth)`: the statements when there
    are extra sources, `where` as in `update_build`."""
    e = L.e
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
    return [
        unknown_table(L, "delete"),
        *aliased_scope(L, q, c),
        *extra_sources(L, q, c, pth, "using", "Using "),
        e.let("out", tok(L)),
        e.match_of(
            L.g(q, "get_with"),
            "w",
            e.seq(),
            ("some", ts(L, e.v("out"), L.call("with_build", e.tup(c, pth, e.v("w"))))),
        ),
        ts(L, e.v("out"), "delete from"),
        tid(L, e.v("out"), L.g(e.v("info"), "sql_name")),
        table_alias(L, q),
        *after_table(q),
        L.if_(L.lt(L.int_(0), L.len_(e.v("extra_sqls"))), *using(c, pth)),
        where(e.v("out"), c, pth, L.g(q, "get_where_"), e.v("scope")),
        *returning_tail(L, q, c, pth, rc),
    ]


def insert_build(L, intro, conflict):
    """The crate's `Insert::build`; `intro(g)`: the statements up to the table name, `conflict(c, pth, g, info,
    tfield)`: the statements of a set `on_conflict` (the let `oc`)."""
    e = L.e
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
    g = lambda f: L.g(q, "get_" + f)
    info = e.v("info")

    def tfield(f):
        return L.call("table_info_field", e.tup(info, e.fld(f, "field_id")))

    def unknown_field(f):
        return cerr(
            L, c, pth, "Unknown field ", L.field_ref_debug(f), " for insert into ", table_ref_debug(L, g("table"))
        )

    return [
        unknown_table(L, "insert"),
        e.let("info", lookup_table(L, c, g("table"))),
        e.let("tkey", g("table")),
        e.let("scope", L.call("scope_new")),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.call(
                "scope_put",
                e.tup(
                    e.v("scope"),
                    L.mk("binding", p("id", e.fld(e.v("tf"), "field_id")), p("table_id", e.v("tkey"))),
                    e.fld(e.v("tf"), "type"),
                ),
            ),
        ),
        e.let("out", tok(L)),
        *intro(g),
        tid(L, e.v("out"), L.g(info, "sql_name")),
        e.let("columns", L.new_list("field_ref")),
        e.let("rows", L.new_list(("list", "expr"))),
        e.match_of(
            g("source"),
            "src",
            None,
            (
                "values",
                e.seq(
                    e.let("row", L.new_list("expr")),
                    L.each(
                        e.v("src"),
                        "sv",
                        L.push(e.v("columns"), e.fld(e.v("sv"), "field")),
                        L.push(e.v("row"), e.fld(e.v("sv"), "value")),
                    ),
                    L.push(e.v("rows"), e.v("row")),
                ),
            ),
            (
                "rows",
                e.seq(
                    L.each(e.fld(e.v("src"), "columns"), "sc", L.push(e.v("columns"), e.v("sc"))),
                    L.each(e.fld(e.v("src"), "rows"), "sr", L.push(e.v("rows"), e.v("sr"))),
                ),
            ),
            (
                "select",
                e.seq(
                    ts(L, e.v("out"), "("),
                    L.cell("good", L.true()),
                    L.cell("ci", L.int_(0)),
                    L.each(
                        e.fld(e.v("src"), "columns"),
                        "sc",
                        L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, e.v("out"), ",")),
                        L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                        e.match_of(
                            tfield(e.v("sc")),
                            "fi",
                            None,
                            ("none", e.seq(unknown_field(e.v("sc")), L.cset("good", L.false()))),
                            ("some", tid(L, e.v("out"), e.fld(e.v("fi"), "sql_name"))),
                        ),
                    ),
                    ts(L, e.v("out"), ")"),
                    e.let("ssel", e.fld(e.v("src"), "select")),
                    e.let(
                        "sb",
                        L.call(
                            "select_build",
                            e.tup(e.v("ssel"), c, pp(L, pth, "Insert select"), L.var("res_count", "many")),
                        ),
                    ),
                    L.ifel(
                        L.not_(L.eq(L.len_(e.fld(e.v("sb"), "type")), L.len_(e.fld(e.v("src"), "columns")))),
                        [
                            cerr(
                                L,
                                c,
                                pth,
                                "Insert select returns ",
                                L.to_s(L.len_(e.fld(e.v("sb"), "type"))),
                                " columns but ",
                                L.to_s(L.len_(e.fld(e.v("src"), "columns"))),
                                " columns were specified",
                            )
                        ],
                        [
                            L.if_(
                                L.cv("good"),
                                L.range_(
                                    L.len_(e.fld(e.v("sb"), "type")),
                                    "k",
                                    e.let(
                                        "fi",
                                        L.unwrap(
                                            tfield(L.get(e.fld(e.v("src"), "columns"), e.v("k"))), "insert column"
                                        ),
                                    ),
                                    e.let("srets", L.g(e.v("ssel"), "get_returning")),
                                    L.call(
                                        "check_assignable",
                                        e.tup(
                                            L.g(c, "errs"),
                                            pth,
                                            e.fld(e.v("fi"), "type"),
                                            L.one_bt(e.fld(L.get(e.fld(e.v("sb"), "type"), e.v("k")), "type")),
                                            L.cond(
                                                L.eq(L.len_(e.v("srets")), L.len_(e.fld(e.v("sb"), "type"))),
                                                L.some("expr", e.fld(L.get(e.v("srets"), e.v("k")), "e")),
                                                L.none("expr"),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ],
                    ),
                    ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
                ),
            ),
        ),
        L.if_(
            L.not_(L.is_tag(g("source"), ["select"])),
            e.let("inserting", L.new_list("str")),
            e.let("column_infos", L.new_list("field_info")),
            L.each(
                e.v("columns"),
                "col",
                e.match_of(
                    tfield(e.v("col")),
                    "fi",
                    None,
                    ("none", unknown_field(e.v("col"))),
                    (
                        "some",
                        e.seq(
                            L.push(e.v("column_infos"), e.v("fi")),
                            L.ifel(
                                contains(L, e.v("inserting"), lambda x: x, e.fld(e.v("col"), "field_id")),
                                [cerr(L, c, pth, "Duplicate field ", L.field_ref_debug(e.v("col")), " in insert")],
                                [L.push(e.v("inserting"), e.fld(e.v("col"), "field_id"))],
                            ),
                        ),
                    ),
                ),
            ),
            L.each(
                L.g(info, "fields"),
                "tf",
                L.if_(
                    L.and_(
                        L.not_(e.fld(e.v("tf"), "type", "opt")),
                        L.not_(L.is_tag(e.fld(e.v("tf"), "type", "type", "type"), ["auto"])),
                        L.not_(contains(L, e.v("inserting"), lambda x: x, e.fld(e.v("tf"), "field_id"))),
                    ),
                    cerr(
                        L,
                        c,
                        pth,
                        "Field ",
                        L.field_ref_debug(
                            L.mk("field_ref", p("field_id", e.fld(e.v("tf"), "field_id")), p("table_id", e.v("tkey")))
                        ),
                        " is a non-optional field but is missing in insert",
                    ),
                ),
            ),
            L.if_(
                L.eq(L.len_(e.v("column_infos")), L.len_(e.v("columns"))),
                ts(L, e.v("out"), "("),
                L.cell("ci", L.int_(0)),
                L.each(
                    e.v("column_infos"),
                    "fi",
                    L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, e.v("out"), ",")),
                    L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                    tid(L, e.v("out"), e.fld(e.v("fi"), "sql_name")),
                ),
                ts(L, e.v("out"), ") values"),
                L.cell("ri", L.int_(0)),
                L.each(
                    e.v("rows"),
                    "row",
                    e.mb.labeled(
                        "rl",
                        e.seq(
                            e.let("rii", L.cv("ri")),
                            L.cset("ri", L.add(L.cv("ri"), L.int_(1))),
                            L.if_(L.lt(L.int_(0), e.v("rii")), ts(L, e.v("out"), ",")),
                            L.if_(
                                L.not_(L.eq(L.len_(e.v("row")), L.len_(e.v("column_infos")))),
                                cerr(
                                    L,
                                    c,
                                    pth,
                                    "Insert row ",
                                    L.to_s(e.v("rii")),
                                    " has ",
                                    L.to_s(L.len_(e.v("row"))),
                                    " values but ",
                                    L.to_s(L.len_(e.v("column_infos"))),
                                    " columns were specified",
                                ),
                                e.mb.return_label("rl"),
                            ),
                            ts(L, e.v("out"), "("),
                            L.range_(
                                L.len_(e.v("row")),
                                "k",
                                L.if_(L.lt(L.int_(0), e.v("k")), ts(L, e.v("out"), ",")),
                                e.let("val", L.get(e.v("row"), e.v("k"))),
                                e.let("fi", L.get(e.v("column_infos"), e.v("k"))),
                                e.let(
                                    "vpath",
                                    pp(
                                        L,
                                        pth,
                                        "Insert row ",
                                        L.to_s(e.v("rii")),
                                        " value ",
                                        L.to_s(e.v("k")),
                                        " (",
                                        L.field_ref_debug(L.get(e.v("columns"), e.v("k"))),
                                        ")",
                                    ),
                                ),
                                e.let("vb", L.build(c, e.v("vpath"), e.v("scope"), e.v("val"))),
                                L.call(
                                    "check_assignable",
                                    e.tup(
                                        L.g(c, "errs"),
                                        e.v("vpath"),
                                        e.fld(e.v("fi"), "type"),
                                        e.fld(e.v("vb"), "type"),
                                        L.some("expr", e.v("val")),
                                    ),
                                ),
                                ts(L, e.v("out"), e.fld(e.v("vb"), "sql")),
                            ),
                            ts(L, e.v("out"), ")"),
                        ),
                    ),
                ),
            ),
        ),
        e.match_of(g("on_conflict"), "oc", e.seq(), ("some", e.seq(*conflict(c, pth, g, info, tfield)))),
        e.let("out_type", L.call("returning_build", e.tup(c, pth, e.v("scope"), e.v("out"), g("returning"), rc))),
        L.ret(built(L, e.v("out_type"), text(L, e.v("out")))),
    ]


def conflict_target(L, c, pth, g, tfield):
    """`on conflict (<field>, ...)` of the conflict target fields (the let `cf`)."""
    e = L.e
    return [
        ts(L, e.v("out"), "on conflict"),
        L.if_(
            L.lt(L.int_(0), L.len_(e.v("cf"))),
            ts(L, e.v("out"), "("),
            L.cell("ci", L.int_(0)),
            L.each(
                e.v("cf"),
                "fr",
                L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, e.v("out"), ",")),
                L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                e.match_of(
                    tfield(e.v("fr")),
                    "fi",
                    None,
                    ("some", tid(L, e.v("out"), e.fld(e.v("fi"), "sql_name"))),
                    (
                        "none",
                        cerr(
                            L,
                            c,
                            pth,
                            "Unknown field ",
                            L.field_ref_debug(e.v("fr")),
                            " in conflict target for insert into ",
                            table_ref_debug(L, g("table")),
                        ),
                    ),
                ),
            ),
            ts(L, e.v("out"), ")"),
        ),
    ]


def conflict_update(L, c, pth, g, info):
    """`do update set ...` of the set pairs (the let `st`), `excluded` bound to the inserted row."""
    e = L.e
    return [
        ts(L, e.v("out"), "do update"),
        e.let("set_scope", L.call("scope_clone", e.v("scope"))),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.call(
                "scope_put",
                e.tup(
                    e.v("set_scope"),
                    L.mk("binding", p("id", e.fld(e.v("tf"), "field_id")), p("table_id", L.s("excluded"))),
                    e.fld(e.v("tf"), "type"),
                ),
            ),
        ),
        e.call_m(L.g(c, "table_aliases"), "put", e.tup(L.s("excluded"), g("table"))),
        L.call("set_build", e.tup(c, pth, e.v("set_scope"), e.v("out"), e.v("st"))),
    ]


def query_head(L, q):
    """The query `q`'s errors (`errs`), context (`qc`), path (`qpath`) and built body (`res`)."""
    e = L.e
    return [
        e.let("errs", L.call("errs_new")),
        e.let("qc", L.call("qctx_new", e.tup(e.v("errs"), L.call("version_tables_info", L.a(0))))),
        e.let("qpath", L.new_list("str", L.cat("Query ", e.fld(q, "name")))),
        e.let(
            "res",
            L.call("query_body_build", e.tup(e.fld(q, "body"), e.v("qc"), e.v("qpath"), e.fld(q, "res_count"))),
        ),
    ]


def column_checks(L, errs_name):
    """The result column `rt` (index `ri`) named, its name unique unless the result is `single`, pushed to `returns`;
    `errs_name`: the let of the errors."""
    e = L.e
    return [
        e.let("rname", e.fld(e.v("rt"), "binding", "id")),
        L.if_(
            L.eq(e.v("rname"), L.s("")),
            L.m(
                e.v(errs_name),
                "err",
                e.tup(
                    e.v("qpath"),
                    L.cat(
                        "Result element ",
                        L.to_s(e.v("ri")),
                        " has no name; name it using `rename` if this is intentional",
                    ),
                ),
            ),
            e.mb.return_label("rl"),
        ),
        L.if_(
            L.and_(
                L.not_(e.v("single")),
                contains(L, e.v("returns"), lambda c: e.fld(c, "name"), e.v("rname")),
            ),
            L.m(
                e.v(errs_name),
                "err",
                e.tup(
                    e.v("qpath"),
                    L.cat(
                        "Result element ",
                        L.to_s(e.v("ri")),
                        " has name ",
                        e.v("rname"),
                        " which is already used by another result element; rename it using `as`",
                    ),
                ),
            ),
            e.mb.return_label("rl"),
        ),
        L.push(e.v("returns"), L.mk("column", p("name", e.v("rname")), p("type", e.fld(e.v("rt"), "type")))),
    ]


def query_errs(L, errs_name):
    """Return the errors (the let `errs_name`), if any."""
    e = L.e
    return L.if_(
        L.lt(L.int_(0), L.len_(L.g(e.v(errs_name), "messages"))),
        L.ret(L.var("query_res", "err", L.g(e.v(errs_name), "messages"))),
    )


def returning_name(L, out, field_binding):
    """The let `name`: the binding of the returned `r` (its rename, written to `out` as `as <rename>`, or its field's,
    `field_binding()` over the field ref `fv`)."""
    e = L.e
    return e.let(
        "name",
        L.match(
            e.fld(e.v("r"), "rename"),
            "rn",
            [
                (
                    "some",
                    L.val(
                        ts(L, out, "as"),
                        tid(L, out, e.v("rn")),
                        L.mk("binding", p("id", e.v("rn")), p("table_id", L.s(""))),
                    ),
                ),
                (
                    "none",
                    L.match(
                        L.g(e.fld(e.v("r"), "e"), "view"),
                        "fv",
                        [("field", field_binding())],
                        empty_binding(L),
                    ),
                ),
            ],
        ),
    )


def returning_count_check(L, rc, cerr_):
    """The returned `fields` checked against the result count `rc` (`cerr_(*msg)` an error)."""
    e = L.e
    return L.match(
        rc,
        "_",
        [
            (
                "none",
                L.if_(
                    L.lt(L.int_(0), L.len_(e.v("fields"))),
                    cerr_("Query has returning values but result count is None"),
                ),
            ),
        ],
        L.if_(
            L.eq(L.len_(e.v("fields")), L.int_(0)),
            cerr_("Query has no returning values but result count is ", L.call("res_count_debug", rc)),
        ),
    )


def exports_schema(L, f, t, group, user_prims, table_extra):
    """`exports` entries: the schema object constructors; `table_extra()`: the dialect's extra `table` entries (after
    `field`)."""
    e = L.e
    return [
        p(
            "table",
            e.rec(
                p("type", t("table")),
                p("field", f("table_field")),
                *table_extra(),
                p("index", f("table_index")),
                p("unique_index", f("table_unique_index")),
                p("primary_key", f("table_primary_key")),
                p("foreign_key", f("table_foreign_key")),
                p("renamed_from", f("table_renamed_from")),
            ),
        ),
        p("field", e.rec(p("type", t("field")), p("renamed_from", f("field_renamed_from")))),
        p("index", e.rec(p("type", t("index")), p("renamed_from", f("index_renamed_from")))),
        p("constraint", e.rec(p("type", t("constraint")), p("renamed_from", f("constraint_renamed_from")))),
        p(
            "custom_type",
            e.rec(
                p("type", t("custom_type")),
                p("renamed_from", f("custom_type_renamed_from")),
                p("field_type", f("custom_type_field_type")),
            ),
        ),
        p(
            "types",
            e.rec(
                p("type", t("type")),
                p("prim", t("type_prim")),
                p("opt", f("type_opt")),
                p("arr", f("type_arr")),
                *[p(n, f("type_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_fields(L, f, t, group, user_prims):
    """`exports` entries: the field constructors."""
    e = L.e
    return [
        p(
            "fields",
            e.rec(
                p("type", t("field_type")),
                p("opt", f("field_opt")),
                p("migrate_fill", f("field_migrate_fill")),
                *[p(n, f("field_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_frames(L, f, t, group):
    """`exports` entries: the window frame constructors."""
    e = L.e
    return [
        p("frame_type", group("frame_type", ["groups", "range", "rows"])),
        p("frame_exclude", group("frame_exclude", ["current_row", "group", "no_others", "ties"])),
        p(
            "frame_bound",
            group(
                "frame_bound", ["current_row", "following", "preceding", "unbounded_following", "unbounded_preceding"]
            ),
        ),
    ]


def exports_select_body(L, f, t, group):
    """`exports` entries: the select body and shared statement constructors."""
    e = L.e
    return [
        p(
            "select_body",
            e.rec(
                p("type", t("select_body")),
                p("new", f("new_select_body")),
                p("new_from", f("new_select_body_from")),
                p("body", f("body_select_body")),
            ),
        ),
        *[
            p(
                kind,
                e.rec(
                    p("type", t(kind)),
                    p("new", f("new_" + kind)),
                    p("build_query", f(kind + "_build_query")),
                    p("build_query_named_res", f(kind + "_build_query_named_res")),
                    p("build_migration", f(kind + "_build_migration")),
                    p("body", f("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
    ]


def exports_tail(L, f, t, group):
    """`exports` entries: the CTE, returning and migration constructors and the remaining types."""
    e = L.e
    return [
        p("cte", e.rec(p("type", t("cte")), p("new", f("cte_new")))),
        p("with", f("with_new")),
        p("returning", f("returning")),
        p("migrate", f("migrate")),
        p("build_query", f("build_query")),
        p("type_debug", f("type_debug")),
        p("order_type", t("order")),
        p("window_frame_type", t("window_frame")),
        p("frame_bound_type", t("frame_bound")),
        p("frame_exclude_type", t("frame_exclude")),
    ]


def exports_version(L, f, t, group):
    """`exports` entries: the version constructors."""
    e = L.e
    return [
        p(
            "version",
            e.rec(
                p("type", t("version")),
                p("new", f("version_new")),
                p("table", f("version_table")),
                p("custom_type", f("version_custom_type")),
                p("build", f("version_build")),
            ),
        ),
    ]


def exports_ops(L, f, t, group, binops, orders, prefix_ops):
    """`exports` entries: the operator and order enums."""
    e = L.e
    return [
        p("binop", group("binop", [t_ for t_, _ in binops])),
        p("prefix_op", group("prefix_op", [t_ for t_, _, _ in prefix_ops])),
        p("order", group("order", [t_ for t_, _ in orders])),
    ]


def exports_results(L, f, t, group):
    """`exports` entries: the result types."""
    e = L.e
    return [
        p("query_res", e.rec(p("type", t("query_res")))),
        p("migration_res", e.rec(p("type", t("migration_res")))),
    ]


def returning_one(L, c, scope, out, errs_of, field_binding):
    """The returned `r` (path `rpath`) built, checked scalar (`errs_of()` the errors; else leaving the label `ro`),
    written to `out` and pushed to `fields` (`field_binding` as in `returning_name`)."""
    e = L.e
    return [
        e.let("rb", build(L, c, e.v("rpath"), scope, e.fld(e.v("r"), "e"))),
        e.match_of(
            L.call("assert_scalar", e.tup(errs_of(), e.v("rpath"), e.fld(e.v("rb"), "type"))),
            "t",
            None,
            ("none", e.mb.return_label("ro")),
            (
                "some",
                e.seq(
                    ts(L, out, e.fld(e.v("rb"), "sql")),
                    returning_name(L, out, field_binding),
                    L.push(e.v("fields"), L.mk("bt", p("binding", e.v("name")), p("type", e.v("t")))),
                ),
            ),
        ),
    ]
