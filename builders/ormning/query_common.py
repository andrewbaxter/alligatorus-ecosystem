"""Shared query-part builders of the good-ormning ports (sqlite, pg, mariadb): the clause and query builders the
dialects' `query/*.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import entry
from .common import contains, text, tid, tok, ts
from .expr_common import build, built, empty_binding, empty_built, pp


def cerr(L, c, pth, *msg):
    return L.cerr_ctx(c, pth, *msg)


def table_ref_debug(L, x):
    return L.cat("TableRef(", L.call("str_debug", x), ")")


def binding_of_ref(L, f):
    builder = L.builder
    return L.mk("binding", entry("id", builder.field(f, "field_id")), entry("table_id", builder.field(f, "table_id")))


def returning_values(L):
    builder = L.builder
    c, pth, scope, out, outputs, rc = [L.a(i) for i in range(6)]
    return [
        builder.let("fields", L.new_list("bt")),
        L.cell("i", L.int_(0)),
        L.each(
            outputs,
            "r",
            builder.module_builder.labeled(
                "ro",
                builder.sequence(
                    L.if_(L.lt(L.int_(0), L.cv("i")), ts(L, out, ",")),
                    builder.let("rpath", pp(L, pth, "Returning ", L.to_s(L.cv("i")))),
                    L.cset("i", L.add(L.cv("i"), L.int_(1))),
                    *returning_one(
                        L, c, scope, out, lambda: L.g(c, "errs"), lambda: binding_of_ref(L, builder.use("fv"))
                    ),
                ),
            ),
        ),
        returning_count_check(L, rc, partial(cerr, L, c, pth)),
        L.ret(builder.use("fields")),
    ]


def lookup_table(L, c, table_id):
    builder = L.builder
    return builder.call_method(L.g(c, "tables"), "get", table_id)


def has_table(L, c, table_id):
    builder = L.builder
    return builder.call_method(L.g(c, "tables"), "has", table_id)


def field_info_of(L, c, f):
    """The field info of the field ref `f` in the context's tables, an option."""
    builder = L.builder
    return L.cond(
        has_table(L, c, builder.field(f, "table_id")),
        L.call(
            "table_info_field",
            builder.tuple(lookup_table(L, c, builder.field(f, "table_id")), builder.field(f, "field_id")),
        ),
        L.none("field_info"),
    )


def table_fields(L, info):
    builder = L.builder
    return L.val(
        builder.let("tfs", L.new_list("bt")),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.push(
                builder.use("tfs"),
                L.mk(
                    "bt",
                    entry(
                        "binding",
                        L.mk(
                            "binding",
                            entry("id", builder.field(builder.use("tf"), "field_id")),
                            entry("table_id", builder.use("tkey")),
                        ),
                    ),
                    entry("type", builder.field(builder.use("tf"), "type")),
                ),
            ),
        ),
        builder.use("tfs"),
    )


def unknown_table(L, kind):
    return L.if_(
        L.not_(has_table(L, L.a(1), L.g(L.a(0), "get_table"))),
        cerr(L, L.a(1), L.a(2), "Unknown table ", table_ref_debug(L, L.g(L.a(0), "get_table")), " for " + kind),
        L.ret(empty_built(L)),
    )


def aliased_scope(L, q, c):
    builder = L.builder
    return [
        builder.let("info", lookup_table(L, c, L.g(q, "get_table"))),
        builder.let("scope", L.call("scope_new")),
        L.each(
            L.g(builder.use("info"), "fields"),
            "tf",
            L.call(
                "scope_put",
                builder.tuple(
                    builder.use("scope"),
                    L.mk(
                        "binding",
                        entry("id", builder.field(builder.use("tf"), "field_id")),
                        entry(
                            "table_id",
                            L.match(
                                L.g(q, "get_alias"), "al", [("some", builder.use("al")), ("none", L.g(q, "get_table"))]
                            ),
                        ),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.match_of(
            L.g(q, "get_alias"),
            "al",
            builder.sequence(),
            (
                "some",
                builder.call_method(
                    L.g(c, "table_aliases"), "put", builder.tuple(builder.use("al"), L.g(q, "get_table"))
                ),
            ),
        ),
    ]


def extra_sources(L, q, c, pth, field, seg):
    builder = L.builder
    return [
        builder.let("extra_sqls", L.new_list("str")),
        L.cell("xi", L.int_(0)),
        L.each(
            L.g(q, "get_" + field),
            "xs",
            builder.let(
                "xb",
                L.call("named_source_build", builder.tuple(c, pp(L, pth, seg, L.to_s(L.cv("xi"))), builder.use("xs"))),
            ),
            L.cset("xi", L.add(L.cv("xi"), L.int_(1))),
            L.each(
                builder.field(builder.use("xb"), "type"),
                "sf",
                L.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("sf"), "binding"),
                        builder.field(builder.use("sf"), "type"),
                    ),
                ),
            ),
            L.push(builder.use("extra_sqls"), builder.field(builder.use("xb"), "sql")),
        ),
    ]


def setter(L, obj, name, field, spec, wrap=None):
    builder, mb = L.builder, L.module_builder
    L.method(
        obj,
        name,
        spec,
        None,
        lambda: [mb.set(L.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def pusher(L, obj, name, field, spec, wrap=None):
    builder = L.builder
    L.method(
        obj,
        name,
        spec,
        None,
        lambda: [L.push(L.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def returning(L, x, rename):
    return L.mk("returning", entry("e", x), entry("rename", rename))


def returning_field(L, f):
    return returning(L, L.call("e_field", f), L.some("str", L.g(f, "id")))


def add_returns(L, obj, field="returning"):
    builder = L.builder
    pusher(L, obj, "return_", field, "expr", lambda x: returning(L, x, L.none("str")))
    pusher(L, obj, "return_field", field, "field", lambda f: returning_field(L, f))
    L.method(
        obj,
        "return_fields",
        ("list", "field"),
        None,
        lambda: [L.each(builder.use("arg"), "f", L.push(L.inner(field), returning_field(L, builder.use("f"))))],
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
        lambda: [L.each(builder.use("arg"), "r", L.push(L.inner(field), builder.use("r")))],
    )


def field_refs(L, list_):
    builder = L.builder
    return L.val(
        builder.let("frs", L.new_list("field_ref")),
        L.each(list_, "frf", L.push(builder.use("frs"), L.call("field_to_ref", builder.use("frf")))),
        builder.use("frs"),
    )


def set_pairs(L, list_):
    builder = L.builder
    return L.val(
        builder.let("sps", L.new_list("set_pair")),
        L.each(
            list_,
            "spx",
            L.push(
                builder.use("sps"),
                L.mk(
                    "set_pair",
                    entry("field", L.call("field_to_ref", L.at(builder.use("spx"), 0))),
                    entry("value", L.at(builder.use("spx"), 1)),
                ),
            ),
        ),
        builder.use("sps"),
    )


def dup_check(L, kind, pair_key):
    """`pair_key`: the field getter of a set pair's field id."""
    builder = L.builder
    return [
        builder.let("seen", L.new_list("str")),
        L.each(
            L.a(1),
            "pv",
            builder.let("fid", L.g(L.at(builder.use("pv"), 0), pair_key)),
            L.if_(
                contains(L, builder.use("seen"), lambda x: x, builder.use("fid")),
                L.panic("Duplicate field ", L.call("str_debug", builder.use("fid")), " in " + kind),
            ),
            L.push(builder.use("seen"), builder.use("fid")),
        ),
    ]


def build_query(L):
    builder = L.builder
    q = L.a(1)
    return [
        *query_head(L, q),
        builder.let("returns", L.new_list("column")),
        builder.let(
            "single",
            L.and_(
                L.eq(L.len_(builder.field(builder.use("res"), "type")), L.int_(1)),
                L.not_(L.is_some(builder.field(q, "res_name"))),
            ),
        ),
        L.cell("i", L.int_(0)),
        L.each(
            builder.field(builder.use("res"), "type"),
            "rt",
            builder.module_builder.labeled(
                "rl",
                builder.sequence(
                    builder.let("ri", L.cv("i")),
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
                    entry("name", builder.field(q, "name")),
                    entry("sql", builder.field(builder.use("res"), "sql")),
                    entry("args", L.g(builder.use("qc"), "args")),
                    entry("returns", builder.use("returns")),
                    entry("res_count", builder.field(q, "res_count")),
                    entry("res_name", builder.field(q, "res_name")),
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

    return L.new(obj, *[entry(n, value(d)) for n, d in fields])


def checked_bool_clause(L, lets, out, c, pth, clause, seg, x, scope):
    """`<clause> <x>` when the optional `x` is set, `x` checked to be a bool; `lets`: the let names of `x`, its path and
    its build."""
    builder = L.builder
    x_name, path_name, built_name = lets
    return builder.match_of(
        x,
        x_name,
        builder.sequence(),
        (
            "some",
            builder.sequence(
                ts(L, out, clause),
                builder.let(path_name, pp(L, pth, seg)),
                builder.let(built_name, build(L, c, builder.use(path_name), scope, builder.use(x_name))),
                L.call(
                    "check_bool",
                    builder.tuple(c, builder.use(path_name), builder.field(builder.use(built_name), "type")),
                ),
                ts(L, out, builder.field(builder.use(built_name), "sql")),
            ),
        ),
    )


def where_clause(L, out, c, pth, where, scope):
    return checked_bool_clause(L, ("wh", "wpath", "wb"), out, c, pth, "where", "Where", where, scope)


def order_clause(L, out, c, pth, orders, scope, seg):
    builder = L.builder
    return L.if_(
        L.lt(L.int_(0), L.len_(orders)),
        ts(L, out, "order by"),
        L.cell("oi", L.int_(0)),
        L.each(
            orders,
            "ob",
            L.if_(L.lt(L.int_(0), L.cv("oi")), ts(L, out, ",")),
            builder.let(
                "obb", L.build(c, pp(L, pth, seg, L.to_s(L.cv("oi"))), scope, builder.field(builder.use("ob"), "expr"))
            ),
            L.cset("oi", L.add(L.cv("oi"), L.int_(1))),
            ts(L, out, builder.field(builder.use("obb"), "sql")),
            ts(L, out, L.call("order_sql", builder.field(builder.use("ob"), "order"))),
        ),
    )


def extra_sql_list(L, kw, counter):
    """`<kw> <sql>, ...` of the extra sources' SQL (the let `extra_sqls`) into `out`."""
    builder = L.builder
    return [
        ts(L, builder.use("out"), kw),
        L.cell(counter, L.int_(0)),
        L.each(
            builder.use("extra_sqls"),
            "xsql",
            L.if_(L.lt(L.int_(0), L.cv(counter)), ts(L, builder.use("out"), ",")),
            L.cset(counter, L.add(L.cv(counter), L.int_(1))),
            ts(L, builder.use("out"), builder.use("xsql")),
        ),
    ]


def table_alias(L, q):
    """`as <alias>` of the statement `q`'s table into `out`."""
    builder = L.builder
    return builder.match_of(
        L.g(q, "get_alias"),
        "al",
        builder.sequence(),
        ("some", builder.sequence(ts(L, builder.use("out"), "as"), tid(L, builder.use("out"), builder.use("al")))),
    )


def returning_tail(L, q, c, pth, rc):
    """The statement `q`'s `returning` clause into `out`, and the built statement."""
    builder = L.builder
    return [
        builder.let(
            "out_type",
            L.call(
                "returning_build",
                builder.tuple(c, pth, builder.use("scope"), builder.use("out"), L.g(q, "get_returning"), rc),
            ),
        ),
        L.ret(built(L, builder.use("out_type"), text(L, builder.use("out")))),
    ]


def update_build(L, after_table, where):
    """The crate's `Update::build`; `after_table(q)`: statements after the table (and alias), `where(out, c, pth,
    where_, scope)`: the `where` clause."""
    builder = L.builder
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
    return [
        unknown_table(L, "update"),
        *aliased_scope(L, q, c),
        *extra_sources(L, q, c, pth, "from", "From "),
        builder.let("out", tok(L)),
        ts(L, builder.use("out"), "update"),
        tid(L, builder.use("out"), L.g(builder.use("info"), "sql_name")),
        table_alias(L, q),
        *after_table(q),
        L.call("set_build", builder.tuple(c, pth, builder.use("scope"), builder.use("out"), L.g(q, "get_values"))),
        L.if_(L.lt(L.int_(0), L.len_(builder.use("extra_sqls"))), *extra_sql_list(L, "from", "fi")),
        where(builder.use("out"), c, pth, L.g(q, "get_where_"), builder.use("scope")),
        *returning_tail(L, q, c, pth, rc),
    ]


def delete_build(L, after_table, using, where):
    """The crate's `Delete::build`; `after_table(q)` as in `update_build`, `using(c, pth)`: the statements when there
    are extra sources, `where` as in `update_build`."""
    builder = L.builder
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
    return [
        unknown_table(L, "delete"),
        *aliased_scope(L, q, c),
        *extra_sources(L, q, c, pth, "using", "Using "),
        builder.let("out", tok(L)),
        builder.match_of(
            L.g(q, "get_with"),
            "w",
            builder.sequence(),
            ("some", ts(L, builder.use("out"), L.call("with_build", builder.tuple(c, pth, builder.use("w"))))),
        ),
        ts(L, builder.use("out"), "delete from"),
        tid(L, builder.use("out"), L.g(builder.use("info"), "sql_name")),
        table_alias(L, q),
        *after_table(q),
        L.if_(L.lt(L.int_(0), L.len_(builder.use("extra_sqls"))), *using(c, pth)),
        where(builder.use("out"), c, pth, L.g(q, "get_where_"), builder.use("scope")),
        *returning_tail(L, q, c, pth, rc),
    ]


def insert_build(L, intro, conflict):
    """The crate's `Insert::build`; `intro(g)`: the statements up to the table name, `conflict(c, pth, g, info,
    tfield)`: the statements of a set `on_conflict` (the let `oc`)."""
    builder = L.builder
    q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

    def g(f):
        return L.g(q, "get_" + f)

    info = builder.use("info")

    def tfield(f):
        return L.call("table_info_field", builder.tuple(info, builder.field(f, "field_id")))

    def unknown_field(f):
        return cerr(
            L, c, pth, "Unknown field ", L.field_ref_debug(f), " for insert into ", table_ref_debug(L, g("table"))
        )

    return [
        unknown_table(L, "insert"),
        builder.let("info", lookup_table(L, c, g("table"))),
        builder.let("tkey", g("table")),
        builder.let("scope", L.call("scope_new")),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.call(
                "scope_put",
                builder.tuple(
                    builder.use("scope"),
                    L.mk(
                        "binding",
                        entry("id", builder.field(builder.use("tf"), "field_id")),
                        entry("table_id", builder.use("tkey")),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.let("out", tok(L)),
        *intro(g),
        tid(L, builder.use("out"), L.g(info, "sql_name")),
        builder.let("columns", L.new_list("field_ref")),
        builder.let("rows", L.new_list(("list", "expr"))),
        builder.match_of(
            g("source"),
            "src",
            None,
            (
                "values",
                builder.sequence(
                    builder.let("row", L.new_list("expr")),
                    L.each(
                        builder.use("src"),
                        "sv",
                        L.push(builder.use("columns"), builder.field(builder.use("sv"), "field")),
                        L.push(builder.use("row"), builder.field(builder.use("sv"), "value")),
                    ),
                    L.push(builder.use("rows"), builder.use("row")),
                ),
            ),
            (
                "rows",
                builder.sequence(
                    L.each(
                        builder.field(builder.use("src"), "columns"),
                        "sc",
                        L.push(builder.use("columns"), builder.use("sc")),
                    ),
                    L.each(
                        builder.field(builder.use("src"), "rows"), "sr", L.push(builder.use("rows"), builder.use("sr"))
                    ),
                ),
            ),
            (
                "select",
                builder.sequence(
                    ts(L, builder.use("out"), "("),
                    L.cell("good", L.true()),
                    L.cell("ci", L.int_(0)),
                    L.each(
                        builder.field(builder.use("src"), "columns"),
                        "sc",
                        L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, builder.use("out"), ",")),
                        L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                        builder.match_of(
                            tfield(builder.use("sc")),
                            "fi",
                            None,
                            ("none", builder.sequence(unknown_field(builder.use("sc")), L.cset("good", L.false()))),
                            ("some", tid(L, builder.use("out"), builder.field(builder.use("fi"), "sql_name"))),
                        ),
                    ),
                    ts(L, builder.use("out"), ")"),
                    builder.let("ssel", builder.field(builder.use("src"), "select")),
                    builder.let(
                        "sb",
                        L.call(
                            "select_build",
                            builder.tuple(
                                builder.use("ssel"), c, pp(L, pth, "Insert select"), L.var("res_count", "many")
                            ),
                        ),
                    ),
                    L.ifel(
                        L.not_(
                            L.eq(
                                L.len_(builder.field(builder.use("sb"), "type")),
                                L.len_(builder.field(builder.use("src"), "columns")),
                            )
                        ),
                        [
                            cerr(
                                L,
                                c,
                                pth,
                                "Insert select returns ",
                                L.to_s(L.len_(builder.field(builder.use("sb"), "type"))),
                                " columns but ",
                                L.to_s(L.len_(builder.field(builder.use("src"), "columns"))),
                                " columns were specified",
                            )
                        ],
                        [
                            L.if_(
                                L.cv("good"),
                                L.range_(
                                    L.len_(builder.field(builder.use("sb"), "type")),
                                    "k",
                                    builder.let(
                                        "fi",
                                        L.unwrap(
                                            tfield(
                                                L.get(builder.field(builder.use("src"), "columns"), builder.use("k"))
                                            ),
                                            "insert column",
                                        ),
                                    ),
                                    builder.let("srets", L.g(builder.use("ssel"), "get_returning")),
                                    L.call(
                                        "check_assignable",
                                        builder.tuple(
                                            L.g(c, "errs"),
                                            pth,
                                            builder.field(builder.use("fi"), "type"),
                                            L.one_bt(
                                                builder.field(
                                                    L.get(builder.field(builder.use("sb"), "type"), builder.use("k")),
                                                    "type",
                                                )
                                            ),
                                            L.cond(
                                                L.eq(
                                                    L.len_(builder.use("srets")),
                                                    L.len_(builder.field(builder.use("sb"), "type")),
                                                ),
                                                L.some(
                                                    "expr",
                                                    builder.field(L.get(builder.use("srets"), builder.use("k")), "e"),
                                                ),
                                                L.none("expr"),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ],
                    ),
                    ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                ),
            ),
        ),
        L.if_(
            L.not_(L.is_tag(g("source"), ["select"])),
            builder.let("inserting", L.new_list("str")),
            builder.let("column_infos", L.new_list("field_info")),
            L.each(
                builder.use("columns"),
                "col",
                builder.match_of(
                    tfield(builder.use("col")),
                    "fi",
                    None,
                    ("none", unknown_field(builder.use("col"))),
                    (
                        "some",
                        builder.sequence(
                            L.push(builder.use("column_infos"), builder.use("fi")),
                            L.ifel(
                                contains(
                                    L,
                                    builder.use("inserting"),
                                    lambda x: x,
                                    builder.field(builder.use("col"), "field_id"),
                                ),
                                [
                                    cerr(
                                        L,
                                        c,
                                        pth,
                                        "Duplicate field ",
                                        L.field_ref_debug(builder.use("col")),
                                        " in insert",
                                    )
                                ],
                                [L.push(builder.use("inserting"), builder.field(builder.use("col"), "field_id"))],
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
                        L.not_(builder.field(builder.use("tf"), "type", "opt")),
                        L.not_(L.is_tag(builder.field(builder.use("tf"), "type", "type", "type"), ["auto"])),
                        L.not_(
                            contains(
                                L, builder.use("inserting"), lambda x: x, builder.field(builder.use("tf"), "field_id")
                            )
                        ),
                    ),
                    cerr(
                        L,
                        c,
                        pth,
                        "Field ",
                        L.field_ref_debug(
                            L.mk(
                                "field_ref",
                                entry("field_id", builder.field(builder.use("tf"), "field_id")),
                                entry("table_id", builder.use("tkey")),
                            )
                        ),
                        " is a non-optional field but is missing in insert",
                    ),
                ),
            ),
            L.if_(
                L.eq(L.len_(builder.use("column_infos")), L.len_(builder.use("columns"))),
                ts(L, builder.use("out"), "("),
                L.cell("ci", L.int_(0)),
                L.each(
                    builder.use("column_infos"),
                    "fi",
                    L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, builder.use("out"), ",")),
                    L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                    tid(L, builder.use("out"), builder.field(builder.use("fi"), "sql_name")),
                ),
                ts(L, builder.use("out"), ") values"),
                L.cell("ri", L.int_(0)),
                L.each(
                    builder.use("rows"),
                    "row",
                    builder.module_builder.labeled(
                        "rl",
                        builder.sequence(
                            builder.let("rii", L.cv("ri")),
                            L.cset("ri", L.add(L.cv("ri"), L.int_(1))),
                            L.if_(L.lt(L.int_(0), builder.use("rii")), ts(L, builder.use("out"), ",")),
                            L.if_(
                                L.not_(L.eq(L.len_(builder.use("row")), L.len_(builder.use("column_infos")))),
                                cerr(
                                    L,
                                    c,
                                    pth,
                                    "Insert row ",
                                    L.to_s(builder.use("rii")),
                                    " has ",
                                    L.to_s(L.len_(builder.use("row"))),
                                    " values but ",
                                    L.to_s(L.len_(builder.use("column_infos"))),
                                    " columns were specified",
                                ),
                                builder.module_builder.return_label("rl"),
                            ),
                            ts(L, builder.use("out"), "("),
                            L.range_(
                                L.len_(builder.use("row")),
                                "k",
                                L.if_(L.lt(L.int_(0), builder.use("k")), ts(L, builder.use("out"), ",")),
                                builder.let("val", L.get(builder.use("row"), builder.use("k"))),
                                builder.let("fi", L.get(builder.use("column_infos"), builder.use("k"))),
                                builder.let(
                                    "vpath",
                                    pp(
                                        L,
                                        pth,
                                        "Insert row ",
                                        L.to_s(builder.use("rii")),
                                        " value ",
                                        L.to_s(builder.use("k")),
                                        " (",
                                        L.field_ref_debug(L.get(builder.use("columns"), builder.use("k"))),
                                        ")",
                                    ),
                                ),
                                builder.let(
                                    "vb", L.build(c, builder.use("vpath"), builder.use("scope"), builder.use("val"))
                                ),
                                L.call(
                                    "check_assignable",
                                    builder.tuple(
                                        L.g(c, "errs"),
                                        builder.use("vpath"),
                                        builder.field(builder.use("fi"), "type"),
                                        builder.field(builder.use("vb"), "type"),
                                        L.some("expr", builder.use("val")),
                                    ),
                                ),
                                ts(L, builder.use("out"), builder.field(builder.use("vb"), "sql")),
                            ),
                            ts(L, builder.use("out"), ")"),
                        ),
                    ),
                ),
            ),
        ),
        builder.match_of(
            g("on_conflict"), "oc", builder.sequence(), ("some", builder.sequence(*conflict(c, pth, g, info, tfield)))
        ),
        builder.let(
            "out_type",
            L.call(
                "returning_build", builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc)
            ),
        ),
        L.ret(built(L, builder.use("out_type"), text(L, builder.use("out")))),
    ]


def conflict_target(L, c, pth, g, tfield):
    """`on conflict (<field>, ...)` of the conflict target fields (the let `cf`)."""
    builder = L.builder
    return [
        ts(L, builder.use("out"), "on conflict"),
        L.if_(
            L.lt(L.int_(0), L.len_(builder.use("cf"))),
            ts(L, builder.use("out"), "("),
            L.cell("ci", L.int_(0)),
            L.each(
                builder.use("cf"),
                "fr",
                L.if_(L.lt(L.int_(0), L.cv("ci")), ts(L, builder.use("out"), ",")),
                L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                builder.match_of(
                    tfield(builder.use("fr")),
                    "fi",
                    None,
                    ("some", tid(L, builder.use("out"), builder.field(builder.use("fi"), "sql_name"))),
                    (
                        "none",
                        cerr(
                            L,
                            c,
                            pth,
                            "Unknown field ",
                            L.field_ref_debug(builder.use("fr")),
                            " in conflict target for insert into ",
                            table_ref_debug(L, g("table")),
                        ),
                    ),
                ),
            ),
            ts(L, builder.use("out"), ")"),
        ),
    ]


def conflict_update(L, c, pth, g, info):
    """`do update set ...` of the set pairs (the let `st`), `excluded` bound to the inserted row."""
    builder = L.builder
    return [
        ts(L, builder.use("out"), "do update"),
        builder.let("set_scope", L.call("scope_clone", builder.use("scope"))),
        L.each(
            L.g(info, "fields"),
            "tf",
            L.call(
                "scope_put",
                builder.tuple(
                    builder.use("set_scope"),
                    L.mk(
                        "binding",
                        entry("id", builder.field(builder.use("tf"), "field_id")),
                        entry("table_id", L.s("excluded")),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.call_method(L.g(c, "table_aliases"), "put", builder.tuple(L.s("excluded"), g("table"))),
        L.call("set_build", builder.tuple(c, pth, builder.use("set_scope"), builder.use("out"), builder.use("st"))),
    ]


def query_head(L, q):
    """The query `q`'s errors (`errs`), context (`qc`), path (`qpath`) and built body (`res`)."""
    builder = L.builder
    return [
        builder.let("errs", L.call("errs_new")),
        builder.let(
            "qc", L.call("qctx_new", builder.tuple(builder.use("errs"), L.call("version_tables_info", L.a(0))))
        ),
        builder.let("qpath", L.new_list("str", L.cat("Query ", builder.field(q, "name")))),
        builder.let(
            "res",
            L.call(
                "query_body_build",
                builder.tuple(
                    builder.field(q, "body"), builder.use("qc"), builder.use("qpath"), builder.field(q, "res_count")
                ),
            ),
        ),
    ]


def column_checks(L, errs_name):
    """The result column `rt` (index `ri`) named, its name unique unless the result is `single`, pushed to `returns`;
    `errs_name`: the let of the errors."""
    builder = L.builder
    return [
        builder.let("rname", builder.field(builder.use("rt"), "binding", "id")),
        L.if_(
            L.eq(builder.use("rname"), L.s("")),
            L.m(
                builder.use(errs_name),
                "err",
                builder.tuple(
                    builder.use("qpath"),
                    L.cat(
                        "Result element ",
                        L.to_s(builder.use("ri")),
                        " has no name; name it using `rename` if this is intentional",
                    ),
                ),
            ),
            builder.module_builder.return_label("rl"),
        ),
        L.if_(
            L.and_(
                L.not_(builder.use("single")),
                contains(L, builder.use("returns"), lambda c: builder.field(c, "name"), builder.use("rname")),
            ),
            L.m(
                builder.use(errs_name),
                "err",
                builder.tuple(
                    builder.use("qpath"),
                    L.cat(
                        "Result element ",
                        L.to_s(builder.use("ri")),
                        " has name ",
                        builder.use("rname"),
                        " which is already used by another result element; rename it using `as`",
                    ),
                ),
            ),
            builder.module_builder.return_label("rl"),
        ),
        L.push(
            builder.use("returns"),
            L.mk(
                "column", entry("name", builder.use("rname")), entry("type", builder.field(builder.use("rt"), "type"))
            ),
        ),
    ]


def query_errs(L, errs_name):
    """Return the errors (the let `errs_name`), if any."""
    builder = L.builder
    return L.if_(
        L.lt(L.int_(0), L.len_(L.g(builder.use(errs_name), "messages"))),
        L.ret(L.var("query_res", "err", L.g(builder.use(errs_name), "messages"))),
    )


def returning_name(L, out, field_binding):
    """The let `name`: the binding of the returned `r` (its rename, written to `out` as `as <rename>`, or its field's,
    `field_binding()` over the field ref `fv`)."""
    builder = L.builder
    return builder.let(
        "name",
        L.match(
            builder.field(builder.use("r"), "rename"),
            "rn",
            [
                (
                    "some",
                    L.val(
                        ts(L, out, "as"),
                        tid(L, out, builder.use("rn")),
                        L.mk("binding", entry("id", builder.use("rn")), entry("table_id", L.s(""))),
                    ),
                ),
                (
                    "none",
                    L.match(
                        L.g(builder.field(builder.use("r"), "e"), "view"),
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
    builder = L.builder
    return L.match(
        rc,
        "_",
        [
            (
                "none",
                L.if_(
                    L.lt(L.int_(0), L.len_(builder.use("fields"))),
                    cerr_("Query has returning values but result count is None"),
                ),
            ),
        ],
        L.if_(
            L.eq(L.len_(builder.use("fields")), L.int_(0)),
            cerr_("Query has no returning values but result count is ", L.call("res_count_debug", rc)),
        ),
    )


def exports_schema(L, f, t, group, user_prims, table_extra):
    """`exports` entries: the schema object constructors; `table_extra()`: the dialect's extra `table` entries (after
    `field`)."""
    builder = L.builder
    return [
        entry(
            "table",
            builder.record(
                entry("type", t("table")),
                entry("field", f("table_field")),
                *table_extra(),
                entry("index", f("table_index")),
                entry("unique_index", f("table_unique_index")),
                entry("primary_key", f("table_primary_key")),
                entry("foreign_key", f("table_foreign_key")),
                entry("renamed_from", f("table_renamed_from")),
            ),
        ),
        entry("field", builder.record(entry("type", t("field")), entry("renamed_from", f("field_renamed_from")))),
        entry("index", builder.record(entry("type", t("index")), entry("renamed_from", f("index_renamed_from")))),
        entry(
            "constraint",
            builder.record(entry("type", t("constraint")), entry("renamed_from", f("constraint_renamed_from"))),
        ),
        entry(
            "custom_type",
            builder.record(
                entry("type", t("custom_type")),
                entry("renamed_from", f("custom_type_renamed_from")),
                entry("field_type", f("custom_type_field_type")),
            ),
        ),
        entry(
            "types",
            builder.record(
                entry("type", t("type")),
                entry("prim", t("type_prim")),
                entry("opt", f("type_opt")),
                entry("arr", f("type_arr")),
                *[entry(n, f("type_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_fields(L, f, t, group, user_prims):
    """`exports` entries: the field constructors."""
    builder = L.builder
    return [
        entry(
            "fields",
            builder.record(
                entry("type", t("field_type")),
                entry("opt", f("field_opt")),
                entry("migrate_fill", f("field_migrate_fill")),
                *[entry(n, f("field_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_frames(L, f, t, group):
    """`exports` entries: the window frame constructors."""
    return [
        entry("frame_type", group("frame_type", ["groups", "range", "rows"])),
        entry("frame_exclude", group("frame_exclude", ["current_row", "group", "no_others", "ties"])),
        entry(
            "frame_bound",
            group(
                "frame_bound", ["current_row", "following", "preceding", "unbounded_following", "unbounded_preceding"]
            ),
        ),
    ]


def exports_select_body(L, f, t, group):
    """`exports` entries: the select body and shared statement constructors."""
    builder = L.builder
    return [
        entry(
            "select_body",
            builder.record(
                entry("type", t("select_body")),
                entry("new", f("new_select_body")),
                entry("new_from", f("new_select_body_from")),
                entry("body", f("body_select_body")),
            ),
        ),
        *[
            entry(
                kind,
                builder.record(
                    entry("type", t(kind)),
                    entry("new", f("new_" + kind)),
                    entry("build_query", f(kind + "_build_query")),
                    entry("build_query_named_res", f(kind + "_build_query_named_res")),
                    entry("build_migration", f(kind + "_build_migration")),
                    entry("body", f("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
    ]


def exports_tail(L, f, t, group):
    """`exports` entries: the CTE, returning and migration constructors and the remaining types."""
    builder = L.builder
    return [
        entry("cte", builder.record(entry("type", t("cte")), entry("new", f("cte_new")))),
        entry("with", f("with_new")),
        entry("returning", f("returning")),
        entry("migrate", f("migrate")),
        entry("build_query", f("build_query")),
        entry("type_debug", f("type_debug")),
        entry("order_type", t("order")),
        entry("window_frame_type", t("window_frame")),
        entry("frame_bound_type", t("frame_bound")),
        entry("frame_exclude_type", t("frame_exclude")),
    ]


def exports_version(L, f, t, group):
    """`exports` entries: the version constructors."""
    builder = L.builder
    return [
        entry(
            "version",
            builder.record(
                entry("type", t("version")),
                entry("new", f("version_new")),
                entry("table", f("version_table")),
                entry("custom_type", f("version_custom_type")),
                entry("build", f("version_build")),
            ),
        ),
    ]


def exports_ops(L, f, t, group, binops, orders, prefix_ops):
    """`exports` entries: the operator and order enums."""
    return [
        entry("binop", group("binop", [t_ for t_, _ in binops])),
        entry("prefix_op", group("prefix_op", [t_ for t_, _, _ in prefix_ops])),
        entry("order", group("order", [t_ for t_, _ in orders])),
    ]


def exports_results(L, f, t, group):
    """`exports` entries: the result types."""
    builder = L.builder
    return [
        entry("query_res", builder.record(entry("type", t("query_res")))),
        entry("migration_res", builder.record(entry("type", t("migration_res")))),
    ]


def returning_one(L, c, scope, out, errs_of, field_binding):
    """The returned `r` (path `rpath`) built, checked scalar (`errs_of()` the errors; else leaving the label `ro`),
    written to `out` and pushed to `fields` (`field_binding` as in `returning_name`)."""
    builder = L.builder
    return [
        builder.let("rb", build(L, c, builder.use("rpath"), scope, builder.field(builder.use("r"), "e"))),
        builder.match_of(
            L.call(
                "assert_scalar",
                builder.tuple(errs_of(), builder.use("rpath"), builder.field(builder.use("rb"), "type")),
            ),
            "t",
            None,
            ("none", builder.module_builder.return_label("ro")),
            (
                "some",
                builder.sequence(
                    ts(L, out, builder.field(builder.use("rb"), "sql")),
                    returning_name(L, out, field_binding),
                    L.push(
                        builder.use("fields"),
                        L.mk("bt", entry("binding", builder.use("name")), entry("type", builder.use("t"))),
                    ),
                ),
            ),
        ),
    ]
