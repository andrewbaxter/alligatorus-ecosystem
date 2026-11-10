"""good-ormning-sqlite.atz, query part: the statements of `sqlite/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`sqlite/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL text with `?N` parameters, the parameters (name and type, in placeholder
order) and the result columns."""

from functools import partial

from ..eco_mb import p
from .query_common import (
    add_returns,
    build_query,
    cerr,
    conflict_target,
    conflict_update,
    delete_build,
    dup_check,
    exports_fields,
    exports_frames,
    exports_ops,
    exports_results,
    exports_schema,
    exports_select_body,
    exports_tail,
    exports_version,
    field_info_of,
    field_refs,
    has_table,
    insert_build,
    lookup_table,
    new_defaulted,
    order_clause,
    pusher,
    returning,
    returning_values,
    set_pairs,
    setter,
    table_fields,
    table_ref_debug,
    update_build,
    where_clause,
)
from . import sqlite_expr
from .common import find

JOIN_TYPES = ["cross", "full", "inner", "left", "right"]
JOIN_SQL = {
    "inner": "inner join",
    "left": "left join",
    "right": "right join",
    "full": "full outer join",
    "cross": "cross join",
}
SB_JOIN_SQL = {"inner": "inner", "left": "left", "right": "right", "full": "full outer", "cross": "cross"}
JUNCTIONS = [
    ("except", "except", "Except"),
    ("intersect", "intersect", "Intersect"),
    ("union", "union", "Union"),
    ("union_all", "union all", "UnionAll"),
]
RES_COUNTS = [("many", "Many"), ("maybe_one", "MaybeOne"), ("none", "None"), ("one", "One")]
CONFLICTS = ["do_nothing", "or_ignore", "or_replace", "or_abort", "or_fail", "or_rollback"]
CONFLICT_SQL = {
    "or_ignore": "or ignore",
    "or_replace": "or replace",
    "or_abort": "or abort",
    "or_fail": "or fail",
    "or_rollback": "or rollback",
}


# the fields of a new `select` (`new_select`)
SELECT_FIELDS = [
    ("distinct", "false"),
    ("group", ("list", "expr")),
    ("having", ("opt", "expr")),
    ("join", ("list", "join")),
    ("junction", ("list", "junction")),
    ("limit", ("opt", "expr")),
    ("offset", ("opt", "expr")),
    ("order", ("list", "order_by")),
    ("returning", ("list", "returning")),
    ("table", "src"),
    ("where_", ("opt", "expr")),
    ("with", ("opt", "with")),
]

# the fields of a new `select_body` (`new_select_body`)
SELECT_BODY_FIELDS = [
    ("distinct", "false"),
    ("group", ("list", "expr")),
    ("join", ("list", "sb_join")),
    ("junctions", ("list", "junction")),
    ("limit", ("opt", "expr")),
    ("offset", ("opt", "expr")),
    ("order", ("list", "order_by")),
    ("returning", ("list", "returning")),
    ("table", "src"),
    ("where_", ("opt", "expr")),
]


def declare(L):
    e, mb = L.e, L.mb
    sqlite_expr.declare(L)
    L.enum("res_count", [t for t, _ in RES_COUNTS])
    L.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    L.union("index_hint", [("indexed_by", "str"), ("not_indexed", None)])
    L.enum("join_type", JOIN_TYPES)
    L.record("func_source", [("name", "str"), ("args", ("list", "expr"))])
    L.record("nested_join", [("base", "named_source"), ("joins", ("list", "join"))])
    L.union(
        "join_source",
        [
            ("empty", None),
            ("func", "func_source"),
            ("nested_join", "nested_join"),
            ("subsel", "select"),
            ("table", "str"),
        ],
    )
    L.record(
        "named_source", [("alias", ("opt", "str")), ("index_hint", ("opt", "index_hint")), ("source", "join_source")]
    )
    L.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    L.union("sb_join_source", [("func", "func_source"), ("subsel", "select_body"), ("table", "str")])
    L.record("sb_named_source", [("alias", ("opt", "str")), ("source", "sb_join_source")])
    L.record("sb_join", [("on", ("opt", "expr")), ("source", "sb_named_source"), ("type", "join_type")])
    L.enum("junction_op", [t for t, _, _ in JUNCTIONS])
    L.record("junction", [("body", "query_body"), ("op", "junction_op")])
    L.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    L.obj(
        "cte",
        [
            ("body", "query_body"),
            ("body_junctions", ("list", "junction")),
            ("columns", ("list", "cte_column")),
            ("table_id", "str"),
        ],
    )
    L.record("with", [("ctes", ("list", "cte")), ("recursive", "bool")])
    L.union(
        "query_body",
        [
            ("delete", "delete"),
            ("insert", "insert"),
            ("select", "select"),
            ("select_body", "select_body"),
            ("update", "update"),
        ],
    )
    L.record("set_pair", [("field", "field_ref"), ("value", "expr")])
    L.record("do_update", [("conflict", ("list", "field_ref")), ("set", ("list", "set_pair"))])
    L.union(
        "insert_conflict",
        [
            ("do_nothing", None),
            ("do_nothing_on", ("list", "field_ref")),
            ("or_ignore", None),
            ("or_replace", None),
            ("or_abort", None),
            ("or_fail", None),
            ("or_rollback", None),
            ("do_update", "do_update"),
        ],
    )
    L.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    L.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    L.union("insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))])
    L.obj(
        "select",
        [
            ("distinct", "bool"),
            ("group", ("list", "expr")),
            ("having", ("opt", "expr")),
            ("join", ("list", "join")),
            ("junction", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("offset", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "named_source"),
            ("where_", ("opt", "expr")),
            ("with", ("opt", "with")),
        ],
        getter_prefix="get_",
    )
    L.obj(
        "select_body",
        [
            ("distinct", "bool"),
            ("group", ("list", "expr")),
            ("join", ("list", "sb_join")),
            ("junctions", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("offset", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "sb_named_source"),
            ("where_", ("opt", "expr")),
        ],
        getter_prefix="get_",
    )
    L.obj(
        "insert",
        [
            ("on_conflict", ("opt", "insert_conflict")),
            ("returning", ("list", "returning")),
            ("source", "insert_source"),
            ("table", "str"),
        ],
        getter_prefix="get_",
    )
    L.obj(
        "update",
        [
            ("alias", ("opt", "str")),
            ("from", ("list", "named_source")),
            ("index_hint", ("opt", "index_hint")),
            ("returning", ("list", "returning")),
            ("table", "str"),
            ("values", ("list", "set_pair")),
            ("where_", ("opt", "expr")),
        ],
        getter_prefix="get_",
    )
    L.obj(
        "delete",
        [
            ("alias", ("opt", "str")),
            ("using", ("list", "named_source")),
            ("index_hint", ("opt", "index_hint")),
            ("returning", ("list", "returning")),
            ("table", "str"),
            ("where_", ("opt", "expr")),
            ("with", ("opt", "with")),
        ],
        getter_prefix="get_",
    )
    L.record(
        "query", [("name", "str"), ("body", "query_body"), ("res_count", "res_count"), ("res_name", ("opt", "str"))]
    )
    L.record("column", [("name", "str"), ("type", "type")])
    L.record(
        "query_out",
        [
            ("name", "str"),
            ("sql", "str"),
            ("args", ("list", "param")),
            ("returns", ("list", "column")),
            ("res_count", "res_count"),
            ("res_name", ("opt", "str")),
        ],
    )
    L.union("query_res", [("ok", "query_out"), ("err", ("list", "str"))])

    for tag, _ in RES_COUNTS:
        L.func("res_count_" + tag, "()", "res_count", lambda tag=tag: [L.ret(L.var("res_count", tag))])
    L.func(
        "res_count_debug",
        "res_count",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(d)) for t, d in RES_COUNTS]))],
    )
    for tag in JOIN_TYPES:
        L.func("join_type_" + tag, "()", "join_type", lambda tag=tag: [L.ret(L.var("join_type", tag))])
    for tag, _, _ in JUNCTIONS:
        L.func("junction_op_" + tag, "()", "junction_op", lambda tag=tag: [L.ret(L.var("junction_op", tag))])
    L.func(
        "junction_op_debug",
        "junction_op",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(d)) for t, _, d in JUNCTIONS]))],
    )
    for tag in CONFLICTS:
        L.func(
            "insert_conflict_" + tag, "()", "insert_conflict", lambda tag=tag: [L.ret(L.var("insert_conflict", tag))]
        )
    L.func("index_hint_indexed_by", "str", "index_hint", lambda: [L.ret(L.var("index_hint", "indexed_by", e.v("arg")))])
    L.func("index_hint_not_indexed", "()", "index_hint", lambda: [L.ret(L.var("index_hint", "not_indexed"))])

    ctx, path = L.a(1), L.a(2)
    tok, ts, tid, text, pp, built = L.tok, L.ts, L.tid, L.text, L.pp, L.built

    def field_ref_debug(x):
        return L.field_ref_debug(x)

    def opt_bt(x):
        return L.mk("bt", p("binding", e.fld(x, "binding")), p("type", L.with_flag(e.fld(x, "type"), "opt", L.true())))

    # ---- shared clause builders (utils.rs)

    rv_args = ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "returning"), "res_count")
    L.func("returning_values_build", rv_args, ("list", "bt"), lambda: returning_values(L))
    L.func(
        "returning_build",
        rv_args,
        ("list", "bt"),
        lambda: [
            L.if_(L.lt(L.int_(0), L.len_(L.a(4))), ts(L.a(3), "returning")),
            L.ret(L.call("returning_values_build", e.tup(*[L.a(i) for i in range(6)]))),
        ],
    )

    L.func(
        "set_build",
        ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "set_pair")),
        None,
        lambda: [
            ts(L.a(3), "set"),
            L.cell("i", L.int_(0)),
            L.each(
                L.a(4),
                "sp",
                e.let("spath", pp(L.a(1), "Set field ", L.to_s(L.cv("i")))),
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L.a(3), ",")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
                e.match_of(
                    field_info_of(L, L.a(0), e.fld(e.v("sp"), "field")),
                    "fi",
                    None,
                    (
                        "none",
                        cerr(
                            L,
                            L.a(0),
                            e.v("spath"),
                            "Set field ",
                            field_ref_debug(e.fld(e.v("sp"), "field")),
                            " is not known",
                        ),
                    ),
                    (
                        "some",
                        e.seq(
                            tid(L.a(3), e.fld(e.v("fi"), "sql_name")),
                            ts(L.a(3), "="),
                            e.let("vb", L.build(L.a(0), e.v("spath"), L.a(2), e.fld(e.v("sp"), "value"))),
                            L.call(
                                "check_assignable",
                                e.tup(
                                    L.g(L.a(0), "errs"),
                                    e.v("spath"),
                                    e.fld(e.v("fi"), "type"),
                                    e.fld(e.v("vb"), "type"),
                                    L.some("expr", e.fld(e.v("sp"), "value")),
                                ),
                            ),
                            ts(L.a(3), e.fld(e.v("vb"), "sql")),
                        ),
                    ),
                ),
            ),
        ],
    )

    def junction_sql(op):
        return L.match(op, "_", [(t, L.s(s)) for t, s, _ in JUNCTIONS])

    def with_build():
        c, pth, w = L.a(0), L.a(1), L.a(2)
        return [
            e.let("out", tok()),
            ts(e.v("out"), "with"),
            L.if_(e.fld(w, "recursive"), ts(e.v("out"), "recursive")),
            L.cell("ci", L.int_(0)),
            L.each(
                e.fld(w, "ctes"),
                "cte",
                L.if_(L.lt(L.int_(0), L.cv("ci")), ts(e.v("out"), ",")),
                e.let("cpath", pp(pth, "CTE ", L.to_s(L.cv("ci")))),
                L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                e.let("cols", L.g(e.v("cte"), "columns")),
                e.let("ctid", L.g(e.v("cte"), "table_id")),
                tid(e.v("out"), e.v("ctid")),
                ts(e.v("out"), "("),
                L.cell("coli", L.int_(0)),
                L.each(
                    e.v("cols"),
                    "col",
                    L.if_(L.lt(L.int_(0), L.cv("coli")), ts(e.v("out"), ",")),
                    L.cset("coli", L.add(L.cv("coli"), L.int_(1))),
                    tid(e.v("out"), e.fld(e.v("col"), "sql_name")),
                ),
                ts(e.v("out"), ")"),
                ts(e.v("out"), "as"),
                ts(e.v("out"), "("),
                L.if_(
                    e.fld(w, "recursive"),
                    e.let("real_errs", L.g(c, "errs")),
                    L.m(c, "set_errs", L.call("errs_new")),
                    e.let(
                        "first",
                        L.call(
                            "query_body_build",
                            e.tup(L.g(e.v("cte"), "body"), c, e.v("cpath"), L.var("res_count", "many")),
                        ),
                    ),
                    L.m(c, "set_errs", e.v("real_errs")),
                    e.let("rfields", L.new_list("field_info")),
                    L.range_(
                        L.len_(e.v("cols")),
                        "k",
                        e.let("col", L.get(e.v("cols"), e.v("k"))),
                        e.match_of(
                            e.fld(e.v("col"), "type"),
                            "want",
                            None,
                            (
                                "some",
                                L.push(
                                    e.v("rfields"),
                                    L.mk(
                                        "field_info",
                                        p("field_id", e.fld(e.v("col"), "field_id")),
                                        p("sql_name", e.fld(e.v("col"), "sql_name")),
                                        p("type", e.v("want")),
                                    ),
                                ),
                            ),
                            (
                                "none",
                                L.if_(
                                    L.lt(e.v("k"), L.len_(e.fld(e.v("first"), "type"))),
                                    L.push(
                                        e.v("rfields"),
                                        L.mk(
                                            "field_info",
                                            p("field_id", e.fld(e.v("col"), "field_id")),
                                            p("sql_name", e.fld(e.v("col"), "sql_name")),
                                            p("type", e.fld(L.get(e.fld(e.v("first"), "type"), e.v("k")), "type")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.call_m(
                        L.g(c, "tables"),
                        "put",
                        e.tup(
                            e.v("ctid"), L.new("table_info", p("sql_name", e.v("ctid")), p("fields", e.v("rfields")))
                        ),
                    ),
                ),
                e.let(
                    "bb",
                    L.call(
                        "query_body_build", e.tup(L.g(e.v("cte"), "body"), c, e.v("cpath"), L.var("res_count", "many"))
                    ),
                ),
                L.if_(
                    L.not_(L.eq(L.len_(e.fld(e.v("bb"), "type")), L.len_(e.v("cols")))),
                    cerr(
                        L,
                        c,
                        e.v("cpath"),
                        "Select returns ",
                        L.to_s(L.len_(e.fld(e.v("bb"), "type"))),
                        " columns but the CTE needs exactly ",
                        L.to_s(L.len_(e.v("cols"))),
                        " columns",
                    ),
                ),
                e.let("fields", L.new_list("field_info")),
                e.let("column_types", L.new_list("type")),
                L.range_(
                    L.len_(e.v("cols")),
                    "k",
                    e.let("col", L.get(e.v("cols"), e.v("k"))),
                    e.let("has_got", L.lt(e.v("k"), L.len_(e.fld(e.v("bb"), "type")))),
                    e.let(
                        "ctype",
                        L.match(
                            e.fld(e.v("col"), "type"),
                            "want",
                            [
                                (
                                    "some",
                                    L.val(
                                        L.if_(
                                            e.v("has_got"),
                                            L.call(
                                                "check_assignable",
                                                e.tup(
                                                    L.g(c, "errs"),
                                                    pp(e.v("cpath"), "Select return ", L.to_s(e.v("k"))),
                                                    e.v("want"),
                                                    L.one_bt(e.fld(L.get(e.fld(e.v("bb"), "type"), e.v("k")), "type")),
                                                    L.none("expr"),
                                                ),
                                            ),
                                        ),
                                        L.some("type", e.v("want")),
                                    ),
                                ),
                                (
                                    "none",
                                    L.cond(
                                        e.v("has_got"),
                                        L.some("type", e.fld(L.get(e.fld(e.v("bb"), "type"), e.v("k")), "type")),
                                        L.none("type"),
                                    ),
                                ),
                            ],
                        ),
                    ),
                    e.match_of(
                        e.v("ctype"),
                        "ct2",
                        None,
                        ("none", e.seq()),
                        (
                            "some",
                            e.seq(
                                L.push(e.v("column_types"), e.v("ct2")),
                                L.push(
                                    e.v("fields"),
                                    L.mk(
                                        "field_info",
                                        p("field_id", e.fld(e.v("col"), "field_id")),
                                        p("sql_name", e.fld(e.v("col"), "sql_name")),
                                        p("type", e.v("ct2")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.call_m(
                    L.g(c, "tables"),
                    "put",
                    e.tup(e.v("ctid"), L.new("table_info", p("sql_name", e.v("ctid")), p("fields", e.v("fields")))),
                ),
                ts(e.v("out"), e.fld(e.v("bb"), "sql")),
                L.cell("ji", L.int_(0)),
                L.each(
                    L.g(e.v("cte"), "body_junctions"),
                    "j",
                    e.let(
                        "jpath",
                        pp(
                            e.v("cpath"),
                            "Junction clause ",
                            L.to_s(L.cv("ji")),
                            " - ",
                            L.call("junction_op_debug", e.fld(e.v("j"), "op")),
                        ),
                    ),
                    L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                    ts(e.v("out"), junction_sql(e.fld(e.v("j"), "op"))),
                    e.let(
                        "jb",
                        L.call(
                            "query_body_build",
                            e.tup(e.fld(e.v("j"), "body"), c, e.v("jpath"), L.var("res_count", "many")),
                        ),
                    ),
                    L.ifel(
                        L.not_(L.eq(L.len_(e.fld(e.v("jb"), "type")), L.len_(e.v("cols")))),
                        [
                            cerr(
                                L,
                                c,
                                e.v("jpath"),
                                "Select returns ",
                                L.to_s(L.len_(e.fld(e.v("jb"), "type"))),
                                " columns but the CTE needs exactly ",
                                L.to_s(L.len_(e.v("cols"))),
                                " columns",
                            )
                        ],
                        [
                            L.range_(
                                L.len_(e.fld(e.v("jb"), "type")),
                                "q",
                                L.if_(
                                    L.lt(e.v("q"), L.len_(e.v("column_types"))),
                                    L.call(
                                        "check_assignable",
                                        e.tup(
                                            L.g(c, "errs"),
                                            pp(e.v("jpath"), "Select return ", L.to_s(e.v("q"))),
                                            L.get(e.v("column_types"), e.v("q")),
                                            L.one_bt(e.fld(L.get(e.fld(e.v("jb"), "type"), e.v("q")), "type")),
                                            L.none("expr"),
                                        ),
                                    ),
                                ),
                            )
                        ],
                    ),
                    ts(e.v("out"), e.fld(e.v("jb"), "sql")),
                ),
                ts(e.v("out"), ")"),
            ),
            L.ret(text(e.v("out"))),
        ]

    L.func("with_build", ("tup", "qctx", ("list", "str"), "with"), "str", with_build)

    def junction_build():
        c, pth, base, js = L.a(0), L.a(1), L.a(2), L.a(3)
        return [
            e.let("out", tok()),
            L.cell("ji", L.int_(0)),
            L.each(
                js,
                "j",
                e.mb.labeled(
                    "jl",
                    e.seq(
                        e.let(
                            "jpath",
                            pp(
                                pth,
                                "Junction clause ",
                                L.to_s(L.cv("ji")),
                                " - ",
                                L.call("junction_op_debug", e.fld(e.v("j"), "op")),
                            ),
                        ),
                        L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                        ts(e.v("out"), junction_sql(e.fld(e.v("j"), "op"))),
                        e.let(
                            "jb",
                            L.call(
                                "query_body_build",
                                e.tup(e.fld(e.v("j"), "body"), c, e.v("jpath"), L.var("res_count", "many")),
                            ),
                        ),
                        L.if_(
                            L.not_(L.eq(L.len_(e.fld(e.v("jb"), "type")), L.len_(base))),
                            cerr(
                                L,
                                c,
                                e.v("jpath"),
                                "Select returns ",
                                L.to_s(L.len_(e.fld(e.v("jb"), "type"))),
                                " columns but the base select has ",
                                L.to_s(L.len_(base)),
                                " columns and these must match exactly",
                            ),
                            e.mb.return_label("jl"),
                        ),
                        L.range_(
                            L.len_(e.fld(e.v("jb"), "type")),
                            "q",
                            L.call(
                                "check_assignable",
                                e.tup(
                                    L.g(c, "errs"),
                                    pp(e.v("jpath"), "Select return ", L.to_s(e.v("q"))),
                                    e.fld(L.get(base, e.v("q")), "type"),
                                    L.one_bt(e.fld(L.get(e.fld(e.v("jb"), "type"), e.v("q")), "type")),
                                    L.none("expr"),
                                ),
                            ),
                        ),
                        ts(e.v("out"), e.fld(e.v("jb"), "sql")),
                    ),
                ),
            ),
            L.ret(text(e.v("out"))),
        ]

    L.func(
        "junction_build", ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "junction")), "str", junction_build
    )

    # ---- select.rs

    def add_join_fields(fields_list, join_type, new_fields):
        """The crate's per-join-type scope update: `fields_list` is a list of bt being extended (nested joins) — given
        as statements over the list."""
        return L.match(
            join_type,
            "_",
            [
                ("inner", L.each(new_fields, "nf", L.push(fields_list, e.v("nf")))),
                ("cross", L.each(new_fields, "nf", L.push(fields_list, e.v("nf")))),
                ("left", L.each(new_fields, "nf", L.push(fields_list, opt_bt(e.v("nf"))))),
                (
                    "right",
                    e.seq(
                        L.range_(
                            L.len_(fields_list),
                            "fo",
                            L.lset(fields_list, e.v("fo"), opt_bt(L.get(fields_list, e.v("fo")))),
                        ),
                        L.each(new_fields, "nf", L.push(fields_list, e.v("nf"))),
                    ),
                ),
                (
                    "full",
                    e.seq(
                        L.range_(
                            L.len_(fields_list),
                            "fo",
                            L.lset(fields_list, e.v("fo"), opt_bt(L.get(fields_list, e.v("fo")))),
                        ),
                        L.each(new_fields, "nf", L.push(fields_list, opt_bt(e.v("nf")))),
                    ),
                ),
            ],
        )

    def add_join_scope(scope, join_type, new_fields):
        def put(x):
            return L.call("scope_put", e.tup(scope, e.fld(x, "binding"), e.fld(x, "type")))

        return L.match(
            join_type,
            "_",
            [
                ("inner", L.each(new_fields, "nf", put(e.v("nf")))),
                ("cross", L.each(new_fields, "nf", put(e.v("nf")))),
                ("left", L.each(new_fields, "nf", put(opt_bt(e.v("nf"))))),
                ("right", e.seq(L.call("scope_opt_all", scope), L.each(new_fields, "nf", put(e.v("nf"))))),
                ("full", e.seq(L.call("scope_opt_all", scope), L.each(new_fields, "nf", put(opt_bt(e.v("nf")))))),
            ],
        )

    def join_sql(t):
        return L.match(t, "_", [(k, L.s(v)) for k, v in JOIN_SQL.items()])

    def func_args(c, pth, out, args):
        return e.seq(
            L.cell("fai", L.int_(0)),
            L.each(
                args,
                "fa",
                L.if_(L.lt(L.int_(0), L.cv("fai")), ts(out, ",")),
                e.let("fab", L.build(c, pp(pth, "Arg ", L.to_s(L.cv("fai"))), L.call("scope_new"), e.v("fa"))),
                L.cset("fai", L.add(L.cv("fai"), L.int_(1))),
                ts(out, e.fld(e.v("fab"), "sql")),
            ),
        )

    def alias_fields(src_alias, fields, out, is_table, table_key):
        """Applies a source alias: `as "a"`, aliases a table, and rebinds the fields under the alias."""
        return e.match_of(
            src_alias,
            "al",
            None,
            ("none", L.ret(built(fields, text(out)))),
            (
                "some",
                e.seq(
                    ts(out, "as"),
                    tid(out, e.v("al")),
                    *(
                        [L.if_(is_table, e.call_m(L.g(L.a(0), "table_aliases"), "put", e.tup(e.v("al"), table_key)))]
                        if is_table is not None
                        else []
                    ),
                    e.let("aliased", L.new_list("bt")),
                    L.each(
                        fields,
                        "af",
                        L.push(
                            e.v("aliased"),
                            L.mk(
                                "bt",
                                p(
                                    "binding",
                                    L.mk(
                                        "binding", p("id", e.fld(e.v("af"), "binding", "id")), p("table_id", e.v("al"))
                                    ),
                                ),
                                p("type", e.fld(e.v("af"), "type")),
                            ),
                        ),
                    ),
                    L.ret(built(e.v("aliased"), text(out))),
                ),
            ),
        )

    def named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            e.let("out", tok()),
            e.let("is_table", L.is_tag(e.fld(src, "source"), ["table"])),
            e.let("tkey", L.match(e.fld(src, "source"), "tk", [("table", e.v("tk"))], L.s(""))),
            e.let(
                "fields",
                L.match(
                    e.fld(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            L.val(
                                e.let(
                                    "sb",
                                    L.call(
                                        "select_build",
                                        e.tup(e.v("js"), c, pp(pth, "From subselect"), L.var("res_count", "many")),
                                    ),
                                ),
                                ts(e.v("out"), "("),
                                ts(e.v("out"), e.fld(e.v("sb"), "sql")),
                                ts(e.v("out"), ")"),
                                e.fld(e.v("sb"), "type"),
                            ),
                        ),
                        (
                            "table",
                            L.val(
                                L.if_(
                                    L.not_(has_table(L, c, e.v("js"))),
                                    cerr(
                                        L,
                                        c,
                                        pp(pth, "From"),
                                        "No table with id ",
                                        table_ref_debug(L, e.v("js")),
                                        " in version",
                                    ),
                                    L.ret(L.empty_built()),
                                ),
                                e.let("info", lookup_table(L, c, e.v("js"))),
                                tid(e.v("out"), L.g(e.v("info"), "sql_name")),
                                e.match_of(
                                    e.fld(src, "index_hint"),
                                    "ih",
                                    e.seq(),
                                    (
                                        "some",
                                        e.match_of(
                                            e.v("ih"),
                                            "ihn",
                                            None,
                                            (
                                                "indexed_by",
                                                e.seq(ts(e.v("out"), "indexed by"), tid(e.v("out"), e.v("ihn"))),
                                            ),
                                            ("not_indexed", ts(e.v("out"), "not indexed")),
                                        ),
                                    ),
                                ),
                                table_fields(L, e.v("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                e.let("fname", e.fld(e.v("js"), "name")),
                                L.ifel(
                                    L.eq(e.v("fname"), L.s("__good_ormning_rarray")),
                                    [func_args(c, pth, e.v("out"), e.fld(e.v("js"), "args"))],
                                    [
                                        ts(e.v("out"), e.v("fname")),
                                        ts(e.v("out"), "("),
                                        func_args(c, pth, e.v("out"), e.fld(e.v("js"), "args")),
                                        ts(e.v("out"), ")"),
                                    ],
                                ),
                                L.cond(
                                    L.or_(
                                        L.eq(e.v("fname"), L.s("rarray")),
                                        L.eq(e.v("fname"), L.s("__good_ormning_rarray")),
                                    ),
                                    L.val(
                                        e.let(
                                            "value_t",
                                            L.cond(
                                                L.lt(L.int_(0), L.len_(e.fld(e.v("js"), "args"))),
                                                L.match(
                                                    L.g(L.get(e.fld(e.v("js"), "args"), L.int_(0)), "view"),
                                                    "pv",
                                                    [
                                                        (
                                                            "param",
                                                            L.some(
                                                                "type",
                                                                L.with_flag(e.fld(e.v("pv"), "type"), "arr", L.false()),
                                                            ),
                                                        )
                                                    ],
                                                    L.none("type"),
                                                ),
                                                L.none("type"),
                                            ),
                                        ),
                                        e.match_of(
                                            e.v("value_t"),
                                            "vt",
                                            None,
                                            (
                                                "none",
                                                e.seq(
                                                    cerr(
                                                        L,
                                                        c,
                                                        pp(pth, "From"),
                                                        "rarray requires a single array parameter argument",
                                                    ),
                                                    L.ret(L.empty_built()),
                                                ),
                                            ),
                                            ("some", e.seq()),
                                        ),
                                        L.new_list(
                                            "bt",
                                            L.mk(
                                                "bt",
                                                p(
                                                    "binding",
                                                    L.mk("binding", p("id", L.s("value")), p("table_id", L.s(""))),
                                                ),
                                                p("type", L.unwrap(e.v("value_t"), "rarray type")),
                                            ),
                                        ),
                                    ),
                                    L.val(
                                        cerr(
                                            L,
                                            c,
                                            pp(pth, "From"),
                                            "Unsupported table function ",
                                            e.v("fname"),
                                            ", its output columns aren't known (supported: rarray)",
                                        ),
                                        L.new_list("bt"),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "nested_join",
                            L.val(
                                e.let("base", L.call("named_source_build", e.tup(c, pth, e.fld(e.v("js"), "base")))),
                                e.let("nfields", L.new_list("bt")),
                                L.each(e.fld(e.v("base"), "type"), "bf", L.push(e.v("nfields"), e.v("bf"))),
                                e.let("inner", tok()),
                                ts(e.v("inner"), e.fld(e.v("base"), "sql")),
                                L.cell("nj", L.int_(0)),
                                L.each(
                                    e.fld(e.v("js"), "joins"),
                                    "j",
                                    e.let("jpath", pp(pth, "Nested join ", L.to_s(L.cv("nj")))),
                                    L.cset("nj", L.add(L.cv("nj"), L.int_(1))),
                                    ts(e.v("inner"), join_sql(e.fld(e.v("j"), "type"))),
                                    e.let(
                                        "jb",
                                        L.call("named_source_build", e.tup(c, e.v("jpath"), e.fld(e.v("j"), "source"))),
                                    ),
                                    ts(e.v("inner"), e.fld(e.v("jb"), "sql")),
                                    add_join_fields(e.v("nfields"), e.fld(e.v("j"), "type"), e.fld(e.v("jb"), "type")),
                                    e.match_of(
                                        e.fld(e.v("j"), "on"),
                                        "on",
                                        e.seq(),
                                        (
                                            "some",
                                            e.seq(
                                                ts(e.v("inner"), "on"),
                                                e.let("jscope", L.call("scope_new")),
                                                L.each(
                                                    e.v("nfields"),
                                                    "sf",
                                                    L.call(
                                                        "scope_put",
                                                        e.tup(
                                                            e.v("jscope"),
                                                            e.fld(e.v("sf"), "binding"),
                                                            e.fld(e.v("sf"), "type"),
                                                        ),
                                                    ),
                                                ),
                                                e.let(
                                                    "onb", L.build(c, pp(e.v("jpath"), "On"), e.v("jscope"), e.v("on"))
                                                ),
                                                ts(e.v("inner"), e.fld(e.v("onb"), "sql")),
                                            ),
                                        ),
                                    ),
                                ),
                                ts(e.v("out"), "("),
                                ts(e.v("out"), text(e.v("inner"))),
                                ts(e.v("out"), ")"),
                                e.v("nfields"),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                    ],
                ),
            ),
            alias_fields(e.fld(src, "alias"), e.v("fields"), e.v("out"), e.v("is_table"), e.v("tkey")),
        ]

    L.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def select_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
        g = lambda f: L.g(q, "get_" + f)
        return [
            e.let("scope", L.call("scope_new")),
            e.let("out", tok()),
            e.match_of(
                g("with"), "w", e.seq(), ("some", ts(e.v("out"), L.call("with_build", e.tup(c, pth, e.v("w")))))
            ),
            ts(e.v("out"), "select"),
            L.if_(g("distinct"), ts(e.v("out"), "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            e.let("src", L.call("named_source_build", e.tup(c, pth, g("table")))),
            L.each(
                e.fld(e.v("src"), "type"),
                "sf",
                L.call("scope_put", e.tup(e.v("scope"), e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type"))),
            ),
            e.let("join_sqls", L.new_list("str")),
            L.cell("ji", L.int_(0)),
            L.each(
                g("join"),
                "j",
                e.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                e.let("jo", tok()),
                ts(e.v("jo"), join_sql(e.fld(e.v("j"), "type"))),
                e.let("jb", L.call("named_source_build", e.tup(c, e.v("jpath"), e.fld(e.v("j"), "source")))),
                ts(e.v("jo"), e.fld(e.v("jb"), "sql")),
                add_join_scope(e.v("scope"), e.fld(e.v("j"), "type"), e.fld(e.v("jb"), "type")),
                e.match_of(
                    e.fld(e.v("j"), "on"),
                    "on",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            ts(e.v("jo"), "on"),
                            e.let("onb", L.build(c, pp(e.v("jpath"), "On"), e.v("scope"), e.v("on"))),
                            L.call("check_bool", e.tup(c, e.v("jpath"), e.fld(e.v("onb"), "type"))),
                            ts(e.v("jo"), e.fld(e.v("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(e.v("join_sqls"), text(e.v("jo"))),
            ),
            e.let(
                "out_type",
                L.call("returning_values_build", e.tup(c, pth, e.v("scope"), e.v("out"), g("returning"), rc)),
            ),
            L.if_(
                L.not_(L.is_tag(e.fld(g("table"), "source"), ["empty"])),
                ts(e.v("out"), "from"),
                ts(e.v("out"), e.fld(e.v("src"), "sql")),
                L.each(e.v("join_sqls"), "js", ts(e.v("out"), e.v("js"))),
            ),
            where_clause(L, e.v("out"), c, pth, g("where_"), e.v("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("group"))),
                ts(e.v("out"), "group by"),
                L.cell("gi", L.int_(0)),
                L.each(
                    g("group"),
                    "gx",
                    L.if_(L.lt(L.int_(0), L.cv("gi")), ts(e.v("out"), ",")),
                    e.let("gb", L.build(c, pp(pth, "Group by ", L.to_s(L.cv("gi"))), e.v("scope"), e.v("gx"))),
                    L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                    ts(e.v("out"), e.fld(e.v("gb"), "sql")),
                ),
            ),
            e.match_of(
                g("having"),
                "hv",
                e.seq(),
                (
                    "some",
                    e.seq(
                        ts(e.v("out"), "having"),
                        e.let("hpath", pp(pth, "Having")),
                        e.let("hb", L.build(c, e.v("hpath"), e.v("scope"), e.v("hv"))),
                        L.call("check_bool", e.tup(c, e.v("hpath"), e.fld(e.v("hb"), "type"))),
                        ts(e.v("out"), e.fld(e.v("hb"), "sql")),
                    ),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(g("junction"))),
                ts(e.v("out"), L.call("junction_build", e.tup(c, pth, e.v("out_type"), g("junction")))),
            ),
            e.let("order_scope", L.call("scope_clone", e.v("scope"))),
            L.each(
                e.v("out_type"),
                "ot",
                L.if_(
                    L.not_(L.eq(e.fld(e.v("ot"), "binding", "id"), L.s(""))),
                    L.call(
                        "scope_put",
                        e.tup(
                            e.v("order_scope"),
                            L.mk("binding", p("id", e.fld(e.v("ot"), "binding", "id")), p("table_id", L.s(""))),
                            e.fld(e.v("ot"), "type"),
                        ),
                    ),
                ),
            ),
            order_clause(L, e.v("out"), c, pth, g("order"), e.v("order_scope"), "Order by "),
            *[
                e.match_of(
                    g(clause),
                    "lo",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            ts(e.v("out"), clause),
                            e.let("lpath", pp(pth, clause)),
                            e.let("lb", L.build(c, e.v("lpath"), e.v("scope"), e.v("lo"))),
                            e.match_of(
                                L.call("assert_scalar", e.tup(L.g(c, "errs"), e.v("lpath"), e.fld(e.v("lb"), "type"))),
                                "lt",
                                e.seq(),
                                (
                                    "some",
                                    L.if_(
                                        L.or_(
                                            L.not_(
                                                L.is_tag(
                                                    e.fld(e.v("lt"), "type", "type"),
                                                    ["any_int", "i16", "i32", "i64", "u32"],
                                                )
                                            ),
                                            e.fld(e.v("lt"), "opt"),
                                        ),
                                        cerr(
                                            L,
                                            c,
                                            e.v("lpath"),
                                            clause,
                                            " must be a non-optional integer, but the expression has type ",
                                            L.call("type_debug", e.v("lt")),
                                        ),
                                    ),
                                ),
                            ),
                            ts(e.v("out"), e.fld(e.v("lb"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            L.ret(built(e.v("out_type"), text(e.v("out")))),
        ]

    L.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)

    # ---- select_body.rs

    def sb_named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            e.let("out", tok()),
            e.let(
                "fields",
                L.match(
                    e.fld(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            L.val(
                                e.let(
                                    "sb",
                                    L.call(
                                        "select_body_build_internal",
                                        e.tup(
                                            e.v("js"),
                                            c,
                                            L.call("scope_new"),
                                            pp(pth, "From subselect"),
                                            L.var("res_count", "many"),
                                        ),
                                    ),
                                ),
                                ts(e.v("out"), "("),
                                ts(e.v("out"), e.fld(e.v("sb"), "sql")),
                                ts(e.v("out"), ")"),
                                e.fld(e.v("sb"), "type"),
                            ),
                        ),
                        (
                            "table",
                            L.val(
                                L.if_(
                                    L.not_(has_table(L, c, e.v("js"))),
                                    cerr(
                                        L, c, pp(pth, "From"), "No known table with id ", table_ref_debug(L, e.v("js"))
                                    ),
                                    L.ret(L.empty_built()),
                                ),
                                e.let("info", lookup_table(L, c, e.v("js"))),
                                e.let("tkey", e.v("js")),
                                tid(e.v("out"), L.g(e.v("info"), "sql_name")),
                                table_fields(L, e.v("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                ts(e.v("out"), e.fld(e.v("js"), "name")),
                                ts(e.v("out"), "("),
                                func_args(c, pth, e.v("out"), e.fld(e.v("js"), "args")),
                                ts(e.v("out"), ")"),
                                L.cond(
                                    L.eq(e.fld(e.v("js"), "name"), L.s("rarray")),
                                    L.new_list(
                                        "bt",
                                        L.mk(
                                            "bt",
                                            p(
                                                "binding",
                                                L.mk("binding", p("id", L.s("value")), p("table_id", L.s(""))),
                                            ),
                                            p("type", L.simple_t("i32")),
                                        ),
                                    ),
                                    L.new_list("bt"),
                                ),
                            ),
                        ),
                    ],
                ),
            ),
            alias_fields(e.fld(src, "alias"), e.v("fields"), e.v("out"), None, None),
        ]

    L.func("sb_named_source_build", ("tup", "qctx", ("list", "str"), "sb_named_source"), "built", sb_named_source_build)

    def select_body_build_internal():
        q, c, inject, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3), L.a(4)
        g = lambda f: L.g(q, "get_" + f)
        return [
            e.let("src", L.call("sb_named_source_build", e.tup(c, pth, g("table")))),
            e.let("scope", L.call("scope_clone", inject)),
            L.each(
                e.fld(e.v("src"), "type"),
                "sf",
                L.call("scope_put", e.tup(e.v("scope"), e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type"))),
            ),
            e.let("join_sqls", L.new_list("str")),
            L.cell("ji", L.int_(0)),
            L.each(
                g("join"),
                "j",
                e.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                e.let("jo", tok()),
                ts(e.v("jo"), L.match(e.fld(e.v("j"), "type"), "_", [(k, L.s(v)) for k, v in SB_JOIN_SQL.items()])),
                ts(e.v("jo"), "join"),
                e.let("jb", L.call("sb_named_source_build", e.tup(c, e.v("jpath"), e.fld(e.v("j"), "source")))),
                ts(e.v("jo"), e.fld(e.v("jb"), "sql")),
                add_join_scope(e.v("scope"), e.fld(e.v("j"), "type"), e.fld(e.v("jb"), "type")),
                e.match_of(
                    e.fld(e.v("j"), "on"),
                    "on",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            ts(e.v("jo"), "on"),
                            e.let("onb", L.build(c, e.v("jpath"), e.v("scope"), e.v("on"))),
                            ts(e.v("jo"), e.fld(e.v("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(e.v("join_sqls"), text(e.v("jo"))),
            ),
            e.let("out", tok()),
            ts(e.v("out"), "select"),
            L.if_(g("distinct"), ts(e.v("out"), "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            e.let(
                "out_type",
                L.call("returning_values_build", e.tup(c, pth, e.v("scope"), e.v("out"), g("returning"), rc)),
            ),
            ts(e.v("out"), "from"),
            ts(e.v("out"), e.fld(e.v("src"), "sql")),
            L.each(e.v("join_sqls"), "js", ts(e.v("out"), e.v("js"))),
            where_clause(L, e.v("out"), c, pth, g("where_"), e.v("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("group"))),
                ts(e.v("out"), "group by"),
                L.cell("gi", L.int_(0)),
                L.each(
                    g("group"),
                    "gx",
                    e.let("gpath", pp(pth, "Group by clause ", L.to_s(L.cv("gi")))),
                    L.if_(L.lt(L.int_(0), L.cv("gi")), ts(e.v("out"), ",")),
                    L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                    e.let("gb", L.build(c, e.v("gpath"), e.v("scope"), e.v("gx"))),
                    ts(e.v("out"), e.fld(e.v("gb"), "sql")),
                ),
            ),
            order_clause(L, e.v("out"), c, pth, g("order"), e.v("scope"), "Order by clause "),
            *[
                e.match_of(
                    g(clause),
                    "lo",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            ts(e.v("out"), clause),
                            e.let("lpath", pp(pth, label)),
                            e.let("lb", L.build(c, e.v("lpath"), e.v("scope"), e.v("lo"))),
                            L.drop(
                                L.call(
                                    "check_general_same",
                                    e.tup(c, e.v("lpath"), e.fld(e.v("lb"), "type"), L.one_bt(L.mk_type("i64"))),
                                )
                            ),
                            ts(e.v("out"), e.fld(e.v("lb"), "sql")),
                        ),
                    ),
                )
                for clause, label in [("limit", "Limit"), ("offset", "Offset")]
            ],
            L.if_(
                L.lt(L.int_(0), L.len_(g("junctions"))),
                ts(e.v("out"), L.call("junction_build", e.tup(c, pth, e.v("out_type"), g("junctions")))),
            ),
            L.ret(built(e.v("out_type"), text(e.v("out")))),
        ]

    L.func(
        "select_body_build_internal",
        ("tup", "select_body", "qctx", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )

    # ---- insert.rs

    def table_scope(info, tkey, alias):
        """A scope of the table's fields (bound under `alias` when given)."""
        return e.seq(
            e.let("scope", L.call("scope_new")),
            L.each(
                L.g(info, "fields"),
                "tf",
                L.call(
                    "scope_put",
                    e.tup(
                        e.v("scope"),
                        L.mk(
                            "binding",
                            p("id", e.fld(e.v("tf"), "field_id")),
                            p("table_id", alias if alias is not None else tkey),
                        ),
                        e.fld(e.v("tf"), "type"),
                    ),
                ),
            ),
        )

    def insert_intro(g):
        return [
            ts(e.v("out"), "insert"),
            e.match_of(
                g("on_conflict"),
                "oc",
                e.seq(),
                (
                    "some",
                    e.match_of(e.v("oc"), "_", e.seq(), *[(k, ts(e.v("out"), v)) for k, v in CONFLICT_SQL.items()]),
                ),
            ),
            ts(e.v("out"), "into"),
        ]

    def insert_conflict(c, pth, g, info, tfield):
        """The crate's conflict clause: a target-less `do_nothing` is the `or ignore` above."""
        return [
            e.let(
                "conflict",
                L.match(
                    e.v("oc"),
                    "ocv",
                    [
                        ("do_nothing", L.some(("list", "field_ref"), L.new_list("field_ref"))),
                        ("do_nothing_on", L.some(("list", "field_ref"), e.v("ocv"))),
                        ("do_update", L.some(("list", "field_ref"), e.fld(e.v("ocv"), "conflict"))),
                    ],
                    L.none(("list", "field_ref")),
                ),
            ),
            e.let(
                "set",
                L.match(
                    e.v("oc"),
                    "ocv",
                    [("do_update", L.some(("list", "set_pair"), e.fld(e.v("ocv"), "set")))],
                    L.none(("list", "set_pair")),
                ),
            ),
            e.match_of(
                e.v("conflict"),
                "cf",
                e.seq(),
                (
                    "some",
                    e.seq(
                        *conflict_target(L, c, pth, g, tfield),
                        e.match_of(
                            e.v("set"),
                            "st",
                            None,
                            ("some", e.seq(*conflict_update(L, c, pth, g, info))),
                            ("none", ts(e.v("out"), "do nothing")),
                        ),
                    ),
                ),
            ),
        ]

    L.func(
        "insert_build",
        ("tup", "insert", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(L, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    def index_hint(q, out):
        return e.match_of(
            L.g(q, "get_index_hint"),
            "ih",
            e.seq(),
            (
                "some",
                e.match_of(
                    e.v("ih"),
                    "ihn",
                    None,
                    ("indexed_by", e.seq(ts(out, "indexed by"), tid(out, e.v("ihn")))),
                    ("not_indexed", ts(out, "not indexed")),
                ),
            ),
        )

    L.func(
        "update_build",
        ("tup", "update", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(L, lambda q: [index_hint(q, e.v("out"))], partial(where_clause, L)),
    )

    L.func(
        "delete_build",
        ("tup", "delete", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            L,
            lambda q: [index_hint(q, e.v("out"))],
            lambda c, pth: [
                cerr(L, c, pth, "SQLite doesn't support `delete ... using`, use a subquery in the `where`")
            ],
            partial(where_clause, L),
        ),
    )

    L.func(
        "query_body_build",
        ("tup", "query_body", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "qb",
                    [
                        ("select", L.call("select_build", e.tup(e.v("qb"), L.a(1), L.a(2), L.a(3)))),
                        (
                            "select_body",
                            L.call(
                                "select_body_build_internal",
                                e.tup(e.v("qb"), L.a(1), L.call("scope_new"), L.a(2), L.a(3)),
                            ),
                        ),
                        ("insert", L.call("insert_build", e.tup(e.v("qb"), L.a(1), L.a(2), L.a(3)))),
                        ("update", L.call("update_build", e.tup(e.v("qb"), L.a(1), L.a(2), L.a(3)))),
                        ("delete", L.call("delete_build", e.tup(e.v("qb"), L.a(1), L.a(2), L.a(3)))),
                    ],
                )
            )
        ],
    )

    # ---- builders (mod.rs)

    for obj in ["select", "select_body"]:
        add_returns(L, obj)
        setter(L, obj, "where_", "where_", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "group", "group", ("list", "expr"))
        setter(L, obj, "limit", "limit", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "offset", "offset", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "distinct", "distinct", "bool")
        L.method(
            obj,
            "order",
            ("tup", "expr", "order"),
            None,
            lambda: [L.push(L.inner("order"), L.mk("order_by", p("expr", L.a(0)), p("order", L.a(1))))],
        )
        L.method(
            obj,
            "orders",
            ("list", ("tup", "expr", "order")),
            None,
            lambda: [L.each(L.call("order_bys", e.v("arg")), "o", L.push(L.inner("order"), e.v("o")))],
        )
    pusher(L, "select", "join", "join", "join")
    pusher(L, "select", "junction", "junction", "junction")
    setter(L, "select", "having", "having", "expr", lambda x: L.some("expr", x))
    setter(L, "select", "with", "with", "with", lambda x: L.some("with", x))
    pusher(L, "select_body", "join", "join", "sb_join")
    pusher(L, "select_body", "junction", "junctions", "junction")
    for obj in ["insert", "update", "delete"]:
        add_returns(L, obj)
    setter(L, "insert", "on_conflict", "on_conflict", "insert_conflict", lambda x: L.some("insert_conflict", x))
    L.method(
        "insert",
        "on_conflict_do_nothing",
        "()",
        None,
        lambda: [mb.set(L.inner("on_conflict"), L.some("insert_conflict", L.var("insert_conflict", "do_nothing")))],
    )

    L.method(
        "insert",
        "on_conflict_do_update",
        ("tup", ("list", "field"), ("list", ("tup", "field", "expr"))),
        None,
        lambda: [
            mb.set(
                L.inner("on_conflict"),
                L.some(
                    "insert_conflict",
                    L.var(
                        "insert_conflict",
                        "do_update",
                        L.mk("do_update", p("conflict", field_refs(L, L.a(0))), p("set", set_pairs(L, L.a(1)))),
                    ),
                ),
            )
        ],
    )
    setter(L, "insert", "source", "source", "insert_source")
    for obj in ["update", "delete"]:
        setter(L, obj, "where_", "where_", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "alias", "alias", "str", lambda x: L.some("str", x))
        setter(L, obj, "index_hint", "index_hint", "index_hint", lambda x: L.some("index_hint", x))
    pusher(L, "update", "from", "from", "named_source")
    pusher(L, "delete", "using", "using", "named_source")
    setter(L, "delete", "with", "with", "with", lambda x: L.some("with", x))

    def table_source(t):
        return L.mk(
            "named_source",
            p("alias", L.none("str")),
            p("index_hint", L.none("index_hint")),
            p("source", L.var("join_source", "table", L.g(t, "id"))),
        )

    def new_select(src):
        return new_defaulted(L, "select", src, SELECT_FIELDS)

    def new_select_body(src):
        return new_defaulted(L, "select_body", src, SELECT_BODY_FIELDS)

    L.func("new_select", "table", "select", lambda: [L.ret(new_select(table_source(e.v("arg"))))])
    L.func("new_select_from", "named_source", "select", lambda: [L.ret(new_select(e.v("arg")))])
    L.func(
        "new_select_body",
        "table",
        "select_body",
        lambda: [
            L.ret(
                new_select_body(
                    L.mk(
                        "sb_named_source",
                        p("alias", L.none("str")),
                        p("source", L.var("sb_join_source", "table", L.g(e.v("arg"), "id"))),
                    )
                )
            )
        ],
    )
    L.func("new_select_body_from", "sb_named_source", "select_body", lambda: [L.ret(new_select_body(e.v("arg")))])

    L.func(
        "new_insert",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "insert",
        lambda: [
            *dup_check(L, "insert", "key"),
            L.ret(
                L.new(
                    "insert",
                    p("on_conflict", L.none("insert_conflict")),
                    p("returning", L.new_list("returning")),
                    p("source", L.var("insert_source", "values", set_pairs(L, L.a(1)))),
                    p("table", L.g(L.a(0), "id")),
                )
            ),
        ],
    )
    L.func(
        "new_update",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "update",
        lambda: [
            *dup_check(L, "update", "key"),
            L.ret(
                L.new(
                    "update",
                    p("alias", L.none("str")),
                    p("from", L.new_list("named_source")),
                    p("index_hint", L.none("index_hint")),
                    p("returning", L.new_list("returning")),
                    p("table", L.g(L.a(0), "id")),
                    p("values", set_pairs(L, L.a(1))),
                    p("where_", L.none("expr")),
                )
            ),
        ],
    )
    L.func(
        "new_delete",
        "table",
        "delete",
        lambda: [
            L.ret(
                L.new(
                    "delete",
                    p("alias", L.none("str")),
                    p("using", L.new_list("named_source")),
                    p("index_hint", L.none("index_hint")),
                    p("returning", L.new_list("returning")),
                    p("table", L.g(e.v("arg"), "id")),
                    p("where_", L.none("expr")),
                    p("with", L.none("with")),
                )
            )
        ],
    )
    for kind in ["delete", "insert", "select", "select_body", "update"]:
        L.func("body_" + kind, kind, "query_body", lambda kind=kind: [L.ret(L.var("query_body", kind, e.v("arg")))])
        if kind == "select_body":
            continue
        L.func(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [
                L.ret(
                    L.mk(
                        "query",
                        p("name", L.a(1)),
                        p("body", L.var("query_body", kind, L.a(0))),
                        p("res_count", L.a(2)),
                        p("res_name", L.none("str")),
                    )
                )
            ],
        )
        L.func(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [
                L.ret(
                    L.mk(
                        "query",
                        p("name", L.a(1)),
                        p("body", L.var("query_body", kind, L.a(0))),
                        p("res_count", L.a(2)),
                        p("res_name", L.some("str", L.a(3))),
                    )
                )
            ],
        )

    # named sources, joins, junctions, ctes
    L.func(
        "named_source",
        ("tup", "join_source", ("opt", "str"), ("opt", "index_hint")),
        "named_source",
        lambda: [L.ret(L.mk("named_source", p("alias", L.a(1)), p("index_hint", L.a(2)), p("source", L.a(0))))],
    )
    L.func("join_source_empty", "()", "join_source", lambda: [L.ret(L.var("join_source", "empty"))])
    L.func(
        "join_source_table",
        "table",
        "join_source",
        lambda: [L.ret(L.var("join_source", "table", L.g(e.v("arg"), "id")))],
    )
    L.func("join_source_table_id", "str", "join_source", lambda: [L.ret(L.var("join_source", "table", e.v("arg")))])
    L.func("join_source_subsel", "select", "join_source", lambda: [L.ret(L.var("join_source", "subsel", e.v("arg")))])
    L.func(
        "join_source_func",
        ("tup", "str", ("list", "expr")),
        "join_source",
        lambda: [L.ret(L.var("join_source", "func", L.mk("func_source", p("name", L.a(0)), p("args", L.a(1)))))],
    )
    L.func(
        "join_source_nested",
        ("tup", "named_source", ("list", "join")),
        "join_source",
        lambda: [
            L.ret(L.var("join_source", "nested_join", L.mk("nested_join", p("base", L.a(0)), p("joins", L.a(1)))))
        ],
    )
    L.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "expr")),
        "join",
        lambda: [L.ret(L.mk("join", p("on", L.a(2)), p("source", L.a(1)), p("type", L.a(0))))],
    )
    L.func(
        "sb_named_source",
        ("tup", "sb_join_source", ("opt", "str")),
        "sb_named_source",
        lambda: [L.ret(L.mk("sb_named_source", p("alias", L.a(1)), p("source", L.a(0))))],
    )
    L.func(
        "sb_join_source_table",
        "table",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "table", L.g(e.v("arg"), "id")))],
    )
    L.func(
        "sb_join_source_table_id",
        "str",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "table", e.v("arg")))],
    )
    L.func(
        "sb_join_source_subsel",
        "select_body",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "subsel", e.v("arg")))],
    )
    L.func(
        "sb_join_source_func",
        ("tup", "str", ("list", "expr")),
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "func", L.mk("func_source", p("name", L.a(0)), p("args", L.a(1)))))],
    )
    L.func(
        "sb_join",
        ("tup", "join_type", "sb_named_source", ("opt", "expr")),
        "sb_join",
        lambda: [L.ret(L.mk("sb_join", p("on", L.a(2)), p("source", L.a(1)), p("type", L.a(0))))],
    )
    L.func(
        "junction",
        ("tup", "junction_op", "query_body"),
        "junction",
        lambda: [L.ret(L.mk("junction", p("body", L.a(1)), p("op", L.a(0))))],
    )
    L.func(
        "cte_new",
        ("tup", "str", "query_body"),
        "cte",
        lambda: [
            L.ret(
                L.new(
                    "cte",
                    p("body", L.a(1)),
                    p("body_junctions", L.new_list("junction")),
                    p("columns", L.new_list("cte_column")),
                    p("table_id", L.a(0)),
                )
            )
        ],
    )
    L.method(
        "cte",
        "column",
        ("tup", "str", "type"),
        None,
        lambda: [
            L.push(
                L.inner("columns"),
                L.mk("cte_column", p("field_id", L.a(0)), p("sql_name", L.a(0)), p("type", L.some("type", L.a(1)))),
            )
        ],
    )
    L.method(
        "cte",
        "column_inferred",
        "str",
        None,
        lambda: [
            L.push(
                L.inner("columns"),
                L.mk("cte_column", p("field_id", e.v("arg")), p("sql_name", e.v("arg")), p("type", L.none("type"))),
            )
        ],
    )
    pusher(L, "cte", "body_junction", "body_junctions", "junction")
    L.func(
        "with_new",
        ("tup", ("list", "cte"), "bool"),
        "with",
        lambda: [L.ret(L.mk("with", p("ctes", L.a(0)), p("recursive", L.a(1))))],
    )
    L.func(
        "insert_source_rows",
        ("tup", ("list", "field"), ("list", ("list", "expr"))),
        "insert_source",
        lambda: [
            L.ret(
                L.var(
                    "insert_source", "rows", L.mk("insert_rows", p("columns", field_refs(L, L.a(0))), p("rows", L.a(1)))
                )
            )
        ],
    )
    L.func(
        "insert_source_select",
        ("tup", ("list", "field"), "select"),
        "insert_source",
        lambda: [
            L.ret(
                L.var(
                    "insert_source",
                    "select",
                    L.mk("insert_select", p("columns", field_refs(L, L.a(0))), p("select", L.a(1))),
                )
            )
        ],
    )
    L.func(
        "insert_conflict_do_nothing_on",
        ("list", "field"),
        "insert_conflict",
        lambda: [L.ret(L.var("insert_conflict", "do_nothing_on", field_refs(L, e.v("arg"))))],
    )
    L.func("returning", ("tup", "expr", ("opt", "str")), "returning", lambda: [L.ret(returning(L, L.a(0), L.a(1)))])

    # ---- generate: queries against a version

    L.func(
        "version_tables_info",
        "version",
        ("map", "str", "table_info"),
        lambda: [
            e.let("out", L.new_map("str", "table_info")),
            L.each(
                L.g(e.v("arg"), "tables"),
                "t",
                e.let("fis", L.new_list("field_info")),
                L.each(
                    L.g(e.v("t"), "fields"),
                    "f",
                    L.push(
                        e.v("fis"),
                        L.mk(
                            "field_info",
                            p("field_id", L.g(e.v("f"), "key")),
                            p("sql_name", L.g(e.v("f"), "id")),
                            p("type", e.fld(L.g(e.v("f"), "type"), "type")),
                        ),
                    ),
                ),
                e.call_m(
                    e.v("out"),
                    "put",
                    e.tup(
                        L.g(e.v("t"), "id"),
                        L.new("table_info", p("sql_name", L.g(e.v("t"), "id")), p("fields", e.v("fis"))),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )

    L.func("build_query", ("tup", "version", "query"), "query_res", lambda: build_query(L))
    for kind in ["insert", "update", "delete"]:
        L.func(
            kind + "_build_migration",
            ("tup", kind, "version"),
            "str",
            lambda kind=kind: [
                e.let("qc", L.call("qctx_new", e.tup(L.call("errs_new"), L.call("version_tables_info", L.a(1))))),
                L.ret(
                    e.fld(
                        L.call(
                            kind + "_build", e.tup(L.a(0), e.v("qc"), L.new_list("str"), L.var("res_count", "none"))
                        ),
                        "sql",
                    )
                ),
            ],
        )

    # ---- migration defaults (field.rs create)

    L.func(
        "migration_default_sql",
        ("tup", "migrate_ctx", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            e.let("f", L.a(3)),
            e.let("ftype", e.fld(L.g(e.v("f"), "type"), "type")),
            e.let("tables", L.new_map("str", "table_info")),
            e.call_m(
                e.v("tables"),
                "put",
                e.tup(
                    L.a(2),
                    L.new(
                        "table_info",
                        p("sql_name", L.a(2)),
                        p(
                            "fields",
                            L.new_list(
                                "field_info",
                                L.mk(
                                    "field_info",
                                    p("field_id", L.g(e.v("f"), "id")),
                                    p("sql_name", L.g(e.v("f"), "id")),
                                    p("type", e.v("ftype")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("qc", L.call("qctx_new", e.tup(L.g(L.a(0), "errs"), e.v("tables")))),
            e.let("res", L.build(e.v("qc"), L.a(1), L.call("scope_new"), L.a(4))),
            L.call(
                "check_assignable",
                e.tup(
                    L.g(e.v("qc"), "errs"),
                    L.a(1),
                    L.mk("type", p("arr", L.false()), p("opt", L.false()), p("type", e.fld(e.v("ftype"), "type"))),
                    e.fld(e.v("res"), "type"),
                    L.some("expr", L.a(4)),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(e.v("qc"), "args"))),
                L.m(
                    L.g(e.v("qc"), "errs"),
                    "err",
                    e.tup(
                        L.a(1),
                        L.cat(
                            "Default expressions must not have any parameters, but this has ",
                            L.to_s(L.len_(L.g(e.v("qc"), "args"))),
                            " parameters",
                        ),
                    ),
                ),
            ),
            L.ret(e.fld(e.v("res"), "sql")),
        ],
    )


def exports(L):
    from .sqlite_expr import BINOPS, LITS, ORDERS, PREFIX_OPS
    from .sqlite_schema import USER_PRIMS

    e = L.e

    def f(name):
        return e.fld(e.v("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return e.rec(*[p(tag, f(prefix + "_" + tag)) for tag in tags])

    return e.rec(
        *exports_version(L, f, t, group),
        *exports_schema(L, f, t, group, USER_PRIMS, lambda: [p("rowid_field", f("table_rowid_field"))]),
        p(
            "prims",
            group(
                "prim",
                [
                    "any_float",
                    "any_int",
                    "any_null",
                    "auto",
                    "bool",
                    "bytes",
                    "f32",
                    "f64",
                    "fixed_offset_time",
                    "i16",
                    "i32",
                    "i64",
                    "string",
                    "u32",
                    "utctime_ms",
                    "utctime_s",
                ],
            ),
        ),
        *exports_fields(L, f, t, group, USER_PRIMS),
        p(
            "expr",
            e.rec(
                p("type", t("expr")),
                p("view_type", t("expr_view")),
                *[p(tag, f(tag)) for tag, _, _ in LITS],
                p("lit_null", f("lit_null")),
                p("lit_array", f("lit_array")),
                p("paren", f("e_paren")),
                p("param", f("e_param")),
                p("field", f("e_field")),
                p("field_ref", f("e_field_ref")),
                p("bin_op", f("e_bin_op")),
                p("bin_op_chain", f("e_bin_op_chain")),
                p("prefix_op", f("e_prefix_op")),
                p("between", f("e_between")),
                p("call", f("e_call")),
                p("call_type", t("e_call")),
                p("case", f("e_case")),
                p("cast", f("e_cast")),
                p("collate", f("e_collate")),
                p("exists", f("e_exists")),
                p("select", f("e_select")),
                p("like", f("e_like")),
                p("window", f("e_window")),
                p("window_frame", f("window_frame")),
                p("fixed_offset", f("fixed_offset")),
                p("order_by_type", t("order_by")),
                p("and", f("expr_and")),
                p("or", f("expr_or")),
                p("field_param", f("field_param")),
                p("field_eq", f("expr_field_eq")),
                p("field_gt", f("expr_field_gt")),
                p("field_gte", f("expr_field_gte")),
                p("field_lt", f("expr_field_lt")),
                p("field_lte", f("expr_field_lte")),
                p("set_field", f("set_field")),
            ),
        ),
        *exports_ops(L, f, t, group, BINOPS, ORDERS, PREFIX_OPS),
        *exports_frames(L, f, t, group),
        p(
            "fns",
            e.rec(
                *[
                    p(n, f("fn_" + n))
                    for n in [
                        "avg",
                        "count",
                        "count_distinct",
                        "dense_rank",
                        "max",
                        "min",
                        "rank",
                        "row_number",
                        "sum",
                        "coalesce",
                        "nullif",
                        "str_to_str",
                        "length",
                        "abs",
                        "fixed",
                        "same_as_first",
                    ]
                ],
                p("as_utc", f("as_utc")),
                p("opt", group("fn_opt", ["never", "any_arg", "always"])),
                p("compute_type", t("compute_type")),
                p("compute_type_const", f("compute_type_const")),
                p("ctx_type", t("qctx")),
                p("bt_type", t("bt")),
                p("binding_type", t("binding")),
                p("assert_scalar", f("assert_scalar")),
                p("check_general_same_type", f("check_general_same_type")),
            ),
        ),
        p(
            "res_count",
            e.rec(
                p("type", t("res_count")),
                *[p(tag, f("res_count_" + tag)) for tag in ["many", "maybe_one", "none", "one"]],
            ),
        ),
        p(
            "select",
            e.rec(
                p("type", t("select")),
                p("new", f("new_select")),
                p("new_from", f("new_select_from")),
                p("build_query", f("select_build_query")),
                p("build_query_named_res", f("select_build_query_named_res")),
                p("body", f("body_select")),
            ),
        ),
        *exports_select_body(L, f, t, group),
        p(
            "insert_conflict",
            e.rec(
                *[
                    p(tag, f("insert_conflict_" + tag))
                    for tag in [
                        "do_nothing",
                        "or_ignore",
                        "or_replace",
                        "or_abort",
                        "or_fail",
                        "or_rollback",
                        "do_nothing_on",
                    ]
                ]
            ),
        ),
        p("insert_source", e.rec(p("rows", f("insert_source_rows")), p("select", f("insert_source_select")))),
        p(
            "index_hint",
            e.rec(p("indexed_by", f("index_hint_indexed_by")), p("not_indexed", f("index_hint_not_indexed"))),
        ),
        p("join_type", group("join_type", ["cross", "full", "inner", "left", "right"])),
        p(
            "source",
            e.rec(
                p("named", f("named_source")),
                p("empty", f("join_source_empty")),
                p("table", f("join_source_table")),
                p("table_id", f("join_source_table_id")),
                p("subsel", f("join_source_subsel")),
                p("func", f("join_source_func")),
                p("nested", f("join_source_nested")),
                p("join", f("join")),
                p("sb_named", f("sb_named_source")),
                p("sb_table", f("sb_join_source_table")),
                p("sb_table_id", f("sb_join_source_table_id")),
                p("sb_subsel", f("sb_join_source_subsel")),
                p("sb_func", f("sb_join_source_func")),
                p("sb_join", f("sb_join")),
                p("join_type", t("join")),
                p("sb_join_type", t("sb_join")),
                p("named_type", t("named_source")),
                p("sb_named_type", t("sb_named_source")),
            ),
        ),
        p(
            "junction",
            e.rec(
                p("new", f("junction")),
                *[
                    p(tag, f("junction_op_" + tag))
                    for tag, _, _ in [("except", 0, 0), ("intersect", 0, 0), ("union", 0, 0), ("union_all", 0, 0)]
                ],
            ),
        ),
        *exports_tail(L, f, t, group),
        p("index_hint_type", t("index_hint")),
        *exports_results(L, f, t, group),
    )
