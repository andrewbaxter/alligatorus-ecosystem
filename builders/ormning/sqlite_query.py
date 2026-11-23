"""good-ormning-sqlite.atz, query part: the statements of `sqlite/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`sqlite/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL text with `?N` parameters, the parameters (name and type, in placeholder
order) and the result columns."""

from functools import partial

from ..eco_mb import entry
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
    builder, mb = L.builder, L.module_builder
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(d)) for t, d in RES_COUNTS]))],
    )
    for tag in JOIN_TYPES:
        L.func("join_type_" + tag, "()", "join_type", lambda tag=tag: [L.ret(L.var("join_type", tag))])
    for tag, _, _ in JUNCTIONS:
        L.func("junction_op_" + tag, "()", "junction_op", lambda tag=tag: [L.ret(L.var("junction_op", tag))])
    L.func(
        "junction_op_debug",
        "junction_op",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(d)) for t, _, d in JUNCTIONS]))],
    )
    for tag in CONFLICTS:
        L.func(
            "insert_conflict_" + tag, "()", "insert_conflict", lambda tag=tag: [L.ret(L.var("insert_conflict", tag))]
        )
    L.func(
        "index_hint_indexed_by",
        "str",
        "index_hint",
        lambda: [L.ret(L.var("index_hint", "indexed_by", builder.use("arg")))],
    )
    L.func("index_hint_not_indexed", "()", "index_hint", lambda: [L.ret(L.var("index_hint", "not_indexed"))])

    tok, ts, tid, text, pp, built = L.tok, L.ts, L.tid, L.text, L.pp, L.built

    def field_ref_debug(x):
        return L.field_ref_debug(x)

    def opt_bt(x):
        return L.mk(
            "bt",
            entry("binding", builder.field(x, "binding")),
            entry("type", L.with_flag(builder.field(x, "type"), "opt", L.true())),
        )

    # ---- shared clause builders (utils.rs)

    rv_args = ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "returning"), "res_count")
    L.func("returning_values_build", rv_args, ("list", "bt"), lambda: returning_values(L))
    L.func(
        "returning_build",
        rv_args,
        ("list", "bt"),
        lambda: [
            L.if_(L.lt(L.int_(0), L.len_(L.a(4))), ts(L.a(3), "returning")),
            L.ret(L.call("returning_values_build", builder.tuple(*[L.a(i) for i in range(6)]))),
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
                builder.let("spath", pp(L.a(1), "Set field ", L.to_s(L.cv("i")))),
                L.if_(L.lt(L.int_(0), L.cv("i")), ts(L.a(3), ",")),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
                builder.match_of(
                    field_info_of(L, L.a(0), builder.field(builder.use("sp"), "field")),
                    "fi",
                    None,
                    (
                        "none",
                        cerr(
                            L,
                            L.a(0),
                            builder.use("spath"),
                            "Set field ",
                            field_ref_debug(builder.field(builder.use("sp"), "field")),
                            " is not known",
                        ),
                    ),
                    (
                        "some",
                        builder.sequence(
                            tid(L.a(3), builder.field(builder.use("fi"), "sql_name")),
                            ts(L.a(3), "="),
                            builder.let(
                                "vb",
                                L.build(
                                    L.a(0), builder.use("spath"), L.a(2), builder.field(builder.use("sp"), "value")
                                ),
                            ),
                            L.call(
                                "check_assignable",
                                builder.tuple(
                                    L.g(L.a(0), "errs"),
                                    builder.use("spath"),
                                    builder.field(builder.use("fi"), "type"),
                                    builder.field(builder.use("vb"), "type"),
                                    L.some("expr", builder.field(builder.use("sp"), "value")),
                                ),
                            ),
                            ts(L.a(3), builder.field(builder.use("vb"), "sql")),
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
            builder.let("out", tok()),
            ts(builder.use("out"), "with"),
            L.if_(builder.field(w, "recursive"), ts(builder.use("out"), "recursive")),
            L.cell("ci", L.int_(0)),
            L.each(
                builder.field(w, "ctes"),
                "cte",
                L.if_(L.lt(L.int_(0), L.cv("ci")), ts(builder.use("out"), ",")),
                builder.let("cpath", pp(pth, "CTE ", L.to_s(L.cv("ci")))),
                L.cset("ci", L.add(L.cv("ci"), L.int_(1))),
                builder.let("cols", L.g(builder.use("cte"), "columns")),
                builder.let("ctid", L.g(builder.use("cte"), "table_id")),
                tid(builder.use("out"), builder.use("ctid")),
                ts(builder.use("out"), "("),
                L.cell("coli", L.int_(0)),
                L.each(
                    builder.use("cols"),
                    "col",
                    L.if_(L.lt(L.int_(0), L.cv("coli")), ts(builder.use("out"), ",")),
                    L.cset("coli", L.add(L.cv("coli"), L.int_(1))),
                    tid(builder.use("out"), builder.field(builder.use("col"), "sql_name")),
                ),
                ts(builder.use("out"), ")"),
                ts(builder.use("out"), "as"),
                ts(builder.use("out"), "("),
                L.if_(
                    builder.field(w, "recursive"),
                    builder.let("real_errs", L.g(c, "errs")),
                    L.m(c, "set_errs", L.call("errs_new")),
                    builder.let(
                        "first",
                        L.call(
                            "query_body_build",
                            builder.tuple(
                                L.g(builder.use("cte"), "body"), c, builder.use("cpath"), L.var("res_count", "many")
                            ),
                        ),
                    ),
                    L.m(c, "set_errs", builder.use("real_errs")),
                    builder.let("rfields", L.new_list("field_info")),
                    L.range_(
                        L.len_(builder.use("cols")),
                        "k",
                        builder.let("col", L.get(builder.use("cols"), builder.use("k"))),
                        builder.match_of(
                            builder.field(builder.use("col"), "type"),
                            "want",
                            None,
                            (
                                "some",
                                L.push(
                                    builder.use("rfields"),
                                    L.mk(
                                        "field_info",
                                        entry("field_id", builder.field(builder.use("col"), "field_id")),
                                        entry("sql_name", builder.field(builder.use("col"), "sql_name")),
                                        entry("type", builder.use("want")),
                                    ),
                                ),
                            ),
                            (
                                "none",
                                L.if_(
                                    L.lt(builder.use("k"), L.len_(builder.field(builder.use("first"), "type"))),
                                    L.push(
                                        builder.use("rfields"),
                                        L.mk(
                                            "field_info",
                                            entry("field_id", builder.field(builder.use("col"), "field_id")),
                                            entry("sql_name", builder.field(builder.use("col"), "sql_name")),
                                            entry(
                                                "type",
                                                builder.field(
                                                    L.get(
                                                        builder.field(builder.use("first"), "type"), builder.use("k")
                                                    ),
                                                    "type",
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        L.g(c, "tables"),
                        "put",
                        builder.tuple(
                            builder.use("ctid"),
                            L.new(
                                "table_info",
                                entry("sql_name", builder.use("ctid")),
                                entry("fields", builder.use("rfields")),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "bb",
                    L.call(
                        "query_body_build",
                        builder.tuple(
                            L.g(builder.use("cte"), "body"), c, builder.use("cpath"), L.var("res_count", "many")
                        ),
                    ),
                ),
                L.if_(
                    L.not_(L.eq(L.len_(builder.field(builder.use("bb"), "type")), L.len_(builder.use("cols")))),
                    cerr(
                        L,
                        c,
                        builder.use("cpath"),
                        "Select returns ",
                        L.to_s(L.len_(builder.field(builder.use("bb"), "type"))),
                        " columns but the CTE needs exactly ",
                        L.to_s(L.len_(builder.use("cols"))),
                        " columns",
                    ),
                ),
                builder.let("fields", L.new_list("field_info")),
                builder.let("column_types", L.new_list("type")),
                L.range_(
                    L.len_(builder.use("cols")),
                    "k",
                    builder.let("col", L.get(builder.use("cols"), builder.use("k"))),
                    builder.let("has_got", L.lt(builder.use("k"), L.len_(builder.field(builder.use("bb"), "type")))),
                    builder.let(
                        "ctype",
                        L.match(
                            builder.field(builder.use("col"), "type"),
                            "want",
                            [
                                (
                                    "some",
                                    L.val(
                                        L.if_(
                                            builder.use("has_got"),
                                            L.call(
                                                "check_assignable",
                                                builder.tuple(
                                                    L.g(c, "errs"),
                                                    pp(
                                                        builder.use("cpath"), "Select return ", L.to_s(builder.use("k"))
                                                    ),
                                                    builder.use("want"),
                                                    L.one_bt(
                                                        builder.field(
                                                            L.get(
                                                                builder.field(builder.use("bb"), "type"),
                                                                builder.use("k"),
                                                            ),
                                                            "type",
                                                        )
                                                    ),
                                                    L.none("expr"),
                                                ),
                                            ),
                                        ),
                                        L.some("type", builder.use("want")),
                                    ),
                                ),
                                (
                                    "none",
                                    L.cond(
                                        builder.use("has_got"),
                                        L.some(
                                            "type",
                                            builder.field(
                                                L.get(builder.field(builder.use("bb"), "type"), builder.use("k")),
                                                "type",
                                            ),
                                        ),
                                        L.none("type"),
                                    ),
                                ),
                            ],
                        ),
                    ),
                    builder.match_of(
                        builder.use("ctype"),
                        "ct2",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                L.push(builder.use("column_types"), builder.use("ct2")),
                                L.push(
                                    builder.use("fields"),
                                    L.mk(
                                        "field_info",
                                        entry("field_id", builder.field(builder.use("col"), "field_id")),
                                        entry("sql_name", builder.field(builder.use("col"), "sql_name")),
                                        entry("type", builder.use("ct2")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    L.g(c, "tables"),
                    "put",
                    builder.tuple(
                        builder.use("ctid"),
                        L.new(
                            "table_info", entry("sql_name", builder.use("ctid")), entry("fields", builder.use("fields"))
                        ),
                    ),
                ),
                ts(builder.use("out"), builder.field(builder.use("bb"), "sql")),
                L.cell("ji", L.int_(0)),
                L.each(
                    L.g(builder.use("cte"), "body_junctions"),
                    "j",
                    builder.let(
                        "jpath",
                        pp(
                            builder.use("cpath"),
                            "Junction clause ",
                            L.to_s(L.cv("ji")),
                            " - ",
                            L.call("junction_op_debug", builder.field(builder.use("j"), "op")),
                        ),
                    ),
                    L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                    ts(builder.use("out"), junction_sql(builder.field(builder.use("j"), "op"))),
                    builder.let(
                        "jb",
                        L.call(
                            "query_body_build",
                            builder.tuple(
                                builder.field(builder.use("j"), "body"),
                                c,
                                builder.use("jpath"),
                                L.var("res_count", "many"),
                            ),
                        ),
                    ),
                    L.ifel(
                        L.not_(L.eq(L.len_(builder.field(builder.use("jb"), "type")), L.len_(builder.use("cols")))),
                        [
                            cerr(
                                L,
                                c,
                                builder.use("jpath"),
                                "Select returns ",
                                L.to_s(L.len_(builder.field(builder.use("jb"), "type"))),
                                " columns but the CTE needs exactly ",
                                L.to_s(L.len_(builder.use("cols"))),
                                " columns",
                            )
                        ],
                        [
                            L.range_(
                                L.len_(builder.field(builder.use("jb"), "type")),
                                "q",
                                L.if_(
                                    L.lt(builder.use("q"), L.len_(builder.use("column_types"))),
                                    L.call(
                                        "check_assignable",
                                        builder.tuple(
                                            L.g(c, "errs"),
                                            pp(builder.use("jpath"), "Select return ", L.to_s(builder.use("q"))),
                                            L.get(builder.use("column_types"), builder.use("q")),
                                            L.one_bt(
                                                builder.field(
                                                    L.get(builder.field(builder.use("jb"), "type"), builder.use("q")),
                                                    "type",
                                                )
                                            ),
                                            L.none("expr"),
                                        ),
                                    ),
                                ),
                            )
                        ],
                    ),
                    ts(builder.use("out"), builder.field(builder.use("jb"), "sql")),
                ),
                ts(builder.use("out"), ")"),
            ),
            L.ret(text(builder.use("out"))),
        ]

    L.func("with_build", ("tup", "qctx", ("list", "str"), "with"), "str", with_build)

    def junction_build():
        c, pth, base, js = L.a(0), L.a(1), L.a(2), L.a(3)
        return [
            builder.let("out", tok()),
            L.cell("ji", L.int_(0)),
            L.each(
                js,
                "j",
                builder.module_builder.labeled(
                    "jl",
                    builder.sequence(
                        builder.let(
                            "jpath",
                            pp(
                                pth,
                                "Junction clause ",
                                L.to_s(L.cv("ji")),
                                " - ",
                                L.call("junction_op_debug", builder.field(builder.use("j"), "op")),
                            ),
                        ),
                        L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                        ts(builder.use("out"), junction_sql(builder.field(builder.use("j"), "op"))),
                        builder.let(
                            "jb",
                            L.call(
                                "query_body_build",
                                builder.tuple(
                                    builder.field(builder.use("j"), "body"),
                                    c,
                                    builder.use("jpath"),
                                    L.var("res_count", "many"),
                                ),
                            ),
                        ),
                        L.if_(
                            L.not_(L.eq(L.len_(builder.field(builder.use("jb"), "type")), L.len_(base))),
                            cerr(
                                L,
                                c,
                                builder.use("jpath"),
                                "Select returns ",
                                L.to_s(L.len_(builder.field(builder.use("jb"), "type"))),
                                " columns but the base select has ",
                                L.to_s(L.len_(base)),
                                " columns and these must match exactly",
                            ),
                            builder.module_builder.return_label("jl"),
                        ),
                        L.range_(
                            L.len_(builder.field(builder.use("jb"), "type")),
                            "q",
                            L.call(
                                "check_assignable",
                                builder.tuple(
                                    L.g(c, "errs"),
                                    pp(builder.use("jpath"), "Select return ", L.to_s(builder.use("q"))),
                                    builder.field(L.get(base, builder.use("q")), "type"),
                                    L.one_bt(
                                        builder.field(
                                            L.get(builder.field(builder.use("jb"), "type"), builder.use("q")), "type"
                                        )
                                    ),
                                    L.none("expr"),
                                ),
                            ),
                        ),
                        ts(builder.use("out"), builder.field(builder.use("jb"), "sql")),
                    ),
                ),
            ),
            L.ret(text(builder.use("out"))),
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
                ("inner", L.each(new_fields, "nf", L.push(fields_list, builder.use("nf")))),
                ("cross", L.each(new_fields, "nf", L.push(fields_list, builder.use("nf")))),
                ("left", L.each(new_fields, "nf", L.push(fields_list, opt_bt(builder.use("nf"))))),
                (
                    "right",
                    builder.sequence(
                        L.range_(
                            L.len_(fields_list),
                            "fo",
                            L.lset(fields_list, builder.use("fo"), opt_bt(L.get(fields_list, builder.use("fo")))),
                        ),
                        L.each(new_fields, "nf", L.push(fields_list, builder.use("nf"))),
                    ),
                ),
                (
                    "full",
                    builder.sequence(
                        L.range_(
                            L.len_(fields_list),
                            "fo",
                            L.lset(fields_list, builder.use("fo"), opt_bt(L.get(fields_list, builder.use("fo")))),
                        ),
                        L.each(new_fields, "nf", L.push(fields_list, opt_bt(builder.use("nf")))),
                    ),
                ),
            ],
        )

    def add_join_scope(scope, join_type, new_fields):
        def put(x):
            return L.call("scope_put", builder.tuple(scope, builder.field(x, "binding"), builder.field(x, "type")))

        return L.match(
            join_type,
            "_",
            [
                ("inner", L.each(new_fields, "nf", put(builder.use("nf")))),
                ("cross", L.each(new_fields, "nf", put(builder.use("nf")))),
                ("left", L.each(new_fields, "nf", put(opt_bt(builder.use("nf"))))),
                (
                    "right",
                    builder.sequence(L.call("scope_opt_all", scope), L.each(new_fields, "nf", put(builder.use("nf")))),
                ),
                (
                    "full",
                    builder.sequence(
                        L.call("scope_opt_all", scope), L.each(new_fields, "nf", put(opt_bt(builder.use("nf"))))
                    ),
                ),
            ],
        )

    def join_sql(t):
        return L.match(t, "_", [(k, L.s(v)) for k, v in JOIN_SQL.items()])

    def func_args(c, pth, out, args):
        return builder.sequence(
            L.cell("fai", L.int_(0)),
            L.each(
                args,
                "fa",
                L.if_(L.lt(L.int_(0), L.cv("fai")), ts(out, ",")),
                builder.let(
                    "fab", L.build(c, pp(pth, "Arg ", L.to_s(L.cv("fai"))), L.call("scope_new"), builder.use("fa"))
                ),
                L.cset("fai", L.add(L.cv("fai"), L.int_(1))),
                ts(out, builder.field(builder.use("fab"), "sql")),
            ),
        )

    def alias_fields(src_alias, fields, out, is_table, table_key):
        """Applies a source alias: `as "a"`, aliases a table, and rebinds the fields under the alias."""
        return builder.match_of(
            src_alias,
            "al",
            None,
            ("none", L.ret(built(fields, text(out)))),
            (
                "some",
                builder.sequence(
                    ts(out, "as"),
                    tid(out, builder.use("al")),
                    *(
                        [
                            L.if_(
                                is_table,
                                builder.call_method(
                                    L.g(L.a(0), "table_aliases"), "put", builder.tuple(builder.use("al"), table_key)
                                ),
                            )
                        ]
                        if is_table is not None
                        else []
                    ),
                    builder.let("aliased", L.new_list("bt")),
                    L.each(
                        fields,
                        "af",
                        L.push(
                            builder.use("aliased"),
                            L.mk(
                                "bt",
                                entry(
                                    "binding",
                                    L.mk(
                                        "binding",
                                        entry("id", builder.field(builder.use("af"), "binding", "id")),
                                        entry("table_id", builder.use("al")),
                                    ),
                                ),
                                entry("type", builder.field(builder.use("af"), "type")),
                            ),
                        ),
                    ),
                    L.ret(built(builder.use("aliased"), text(out))),
                ),
            ),
        )

    def named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            builder.let("out", tok()),
            builder.let("is_table", L.is_tag(builder.field(src, "source"), ["table"])),
            builder.let("tkey", L.match(builder.field(src, "source"), "tk", [("table", builder.use("tk"))], L.s(""))),
            builder.let(
                "fields",
                L.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            L.val(
                                builder.let(
                                    "sb",
                                    L.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("js"), c, pp(pth, "From subselect"), L.var("res_count", "many")
                                        ),
                                    ),
                                ),
                                ts(builder.use("out"), "("),
                                ts(builder.use("out"), builder.field(builder.use("sb"), "sql")),
                                ts(builder.use("out"), ")"),
                                builder.field(builder.use("sb"), "type"),
                            ),
                        ),
                        (
                            "table",
                            L.val(
                                L.if_(
                                    L.not_(has_table(L, c, builder.use("js"))),
                                    cerr(
                                        L,
                                        c,
                                        pp(pth, "From"),
                                        "No table with id ",
                                        table_ref_debug(L, builder.use("js")),
                                        " in version",
                                    ),
                                    L.ret(L.empty_built()),
                                ),
                                builder.let("info", lookup_table(L, c, builder.use("js"))),
                                tid(builder.use("out"), L.g(builder.use("info"), "sql_name")),
                                builder.match_of(
                                    builder.field(src, "index_hint"),
                                    "ih",
                                    builder.sequence(),
                                    (
                                        "some",
                                        builder.match_of(
                                            builder.use("ih"),
                                            "ihn",
                                            None,
                                            (
                                                "indexed_by",
                                                builder.sequence(
                                                    ts(builder.use("out"), "indexed by"),
                                                    tid(builder.use("out"), builder.use("ihn")),
                                                ),
                                            ),
                                            ("not_indexed", ts(builder.use("out"), "not indexed")),
                                        ),
                                    ),
                                ),
                                table_fields(L, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                builder.let("fname", builder.field(builder.use("js"), "name")),
                                L.ifel(
                                    L.eq(builder.use("fname"), L.s("__good_ormning_rarray")),
                                    [func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args"))],
                                    [
                                        ts(builder.use("out"), builder.use("fname")),
                                        ts(builder.use("out"), "("),
                                        func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args")),
                                        ts(builder.use("out"), ")"),
                                    ],
                                ),
                                L.cond(
                                    L.or_(
                                        L.eq(builder.use("fname"), L.s("rarray")),
                                        L.eq(builder.use("fname"), L.s("__good_ormning_rarray")),
                                    ),
                                    L.val(
                                        builder.let(
                                            "value_t",
                                            L.cond(
                                                L.lt(L.int_(0), L.len_(builder.field(builder.use("js"), "args"))),
                                                L.match(
                                                    L.g(
                                                        L.get(builder.field(builder.use("js"), "args"), L.int_(0)),
                                                        "view",
                                                    ),
                                                    "pv",
                                                    [
                                                        (
                                                            "param",
                                                            L.some(
                                                                "type",
                                                                L.with_flag(
                                                                    builder.field(builder.use("pv"), "type"),
                                                                    "arr",
                                                                    L.false(),
                                                                ),
                                                            ),
                                                        )
                                                    ],
                                                    L.none("type"),
                                                ),
                                                L.none("type"),
                                            ),
                                        ),
                                        builder.match_of(
                                            builder.use("value_t"),
                                            "vt",
                                            None,
                                            (
                                                "none",
                                                builder.sequence(
                                                    cerr(
                                                        L,
                                                        c,
                                                        pp(pth, "From"),
                                                        "rarray requires a single array parameter argument",
                                                    ),
                                                    L.ret(L.empty_built()),
                                                ),
                                            ),
                                            ("some", builder.sequence()),
                                        ),
                                        L.new_list(
                                            "bt",
                                            L.mk(
                                                "bt",
                                                entry(
                                                    "binding",
                                                    L.mk(
                                                        "binding", entry("id", L.s("value")), entry("table_id", L.s(""))
                                                    ),
                                                ),
                                                entry("type", L.unwrap(builder.use("value_t"), "rarray type")),
                                            ),
                                        ),
                                    ),
                                    L.val(
                                        cerr(
                                            L,
                                            c,
                                            pp(pth, "From"),
                                            "Unsupported table function ",
                                            builder.use("fname"),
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
                                builder.let(
                                    "base",
                                    L.call(
                                        "named_source_build",
                                        builder.tuple(c, pth, builder.field(builder.use("js"), "base")),
                                    ),
                                ),
                                builder.let("nfields", L.new_list("bt")),
                                L.each(
                                    builder.field(builder.use("base"), "type"),
                                    "bf",
                                    L.push(builder.use("nfields"), builder.use("bf")),
                                ),
                                builder.let("inner", tok()),
                                ts(builder.use("inner"), builder.field(builder.use("base"), "sql")),
                                L.cell("nj", L.int_(0)),
                                L.each(
                                    builder.field(builder.use("js"), "joins"),
                                    "j",
                                    builder.let("jpath", pp(pth, "Nested join ", L.to_s(L.cv("nj")))),
                                    L.cset("nj", L.add(L.cv("nj"), L.int_(1))),
                                    ts(builder.use("inner"), join_sql(builder.field(builder.use("j"), "type"))),
                                    builder.let(
                                        "jb",
                                        L.call(
                                            "named_source_build",
                                            builder.tuple(
                                                c, builder.use("jpath"), builder.field(builder.use("j"), "source")
                                            ),
                                        ),
                                    ),
                                    ts(builder.use("inner"), builder.field(builder.use("jb"), "sql")),
                                    add_join_fields(
                                        builder.use("nfields"),
                                        builder.field(builder.use("j"), "type"),
                                        builder.field(builder.use("jb"), "type"),
                                    ),
                                    builder.match_of(
                                        builder.field(builder.use("j"), "on"),
                                        "on",
                                        builder.sequence(),
                                        (
                                            "some",
                                            builder.sequence(
                                                ts(builder.use("inner"), "on"),
                                                builder.let("jscope", L.call("scope_new")),
                                                L.each(
                                                    builder.use("nfields"),
                                                    "sf",
                                                    L.call(
                                                        "scope_put",
                                                        builder.tuple(
                                                            builder.use("jscope"),
                                                            builder.field(builder.use("sf"), "binding"),
                                                            builder.field(builder.use("sf"), "type"),
                                                        ),
                                                    ),
                                                ),
                                                builder.let(
                                                    "onb",
                                                    L.build(
                                                        c,
                                                        pp(builder.use("jpath"), "On"),
                                                        builder.use("jscope"),
                                                        builder.use("on"),
                                                    ),
                                                ),
                                                ts(builder.use("inner"), builder.field(builder.use("onb"), "sql")),
                                            ),
                                        ),
                                    ),
                                ),
                                ts(builder.use("out"), "("),
                                ts(builder.use("out"), text(builder.use("inner"))),
                                ts(builder.use("out"), ")"),
                                builder.use("nfields"),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                    ],
                ),
            ),
            alias_fields(
                builder.field(src, "alias"),
                builder.use("fields"),
                builder.use("out"),
                builder.use("is_table"),
                builder.use("tkey"),
            ),
        ]

    L.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def select_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

        def g(f):
            return L.g(q, "get_" + f)

        return [
            builder.let("scope", L.call("scope_new")),
            builder.let("out", tok()),
            builder.match_of(
                g("with"),
                "w",
                builder.sequence(),
                ("some", ts(builder.use("out"), L.call("with_build", builder.tuple(c, pth, builder.use("w"))))),
            ),
            ts(builder.use("out"), "select"),
            L.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let("src", L.call("named_source_build", builder.tuple(c, pth, g("table")))),
            L.each(
                builder.field(builder.use("src"), "type"),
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
            builder.let("join_sqls", L.new_list("str")),
            L.cell("ji", L.int_(0)),
            L.each(
                g("join"),
                "j",
                builder.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                builder.let("jo", tok()),
                ts(builder.use("jo"), join_sql(builder.field(builder.use("j"), "type"))),
                builder.let(
                    "jb",
                    L.call(
                        "named_source_build",
                        builder.tuple(c, builder.use("jpath"), builder.field(builder.use("j"), "source")),
                    ),
                ),
                ts(builder.use("jo"), builder.field(builder.use("jb"), "sql")),
                add_join_scope(
                    builder.use("scope"),
                    builder.field(builder.use("j"), "type"),
                    builder.field(builder.use("jb"), "type"),
                ),
                builder.match_of(
                    builder.field(builder.use("j"), "on"),
                    "on",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("jo"), "on"),
                            builder.let(
                                "onb",
                                L.build(c, pp(builder.use("jpath"), "On"), builder.use("scope"), builder.use("on")),
                            ),
                            L.call(
                                "check_bool",
                                builder.tuple(c, builder.use("jpath"), builder.field(builder.use("onb"), "type")),
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(builder.use("join_sqls"), text(builder.use("jo"))),
            ),
            builder.let(
                "out_type",
                L.call(
                    "returning_values_build",
                    builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc),
                ),
            ),
            L.if_(
                L.not_(L.is_tag(builder.field(g("table"), "source"), ["empty"])),
                ts(builder.use("out"), "from"),
                ts(builder.use("out"), builder.field(builder.use("src"), "sql")),
                L.each(builder.use("join_sqls"), "js", ts(builder.use("out"), builder.use("js"))),
            ),
            where_clause(L, builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("group"))),
                ts(builder.use("out"), "group by"),
                L.cell("gi", L.int_(0)),
                L.each(
                    g("group"),
                    "gx",
                    L.if_(L.lt(L.int_(0), L.cv("gi")), ts(builder.use("out"), ",")),
                    builder.let(
                        "gb",
                        L.build(c, pp(pth, "Group by ", L.to_s(L.cv("gi"))), builder.use("scope"), builder.use("gx")),
                    ),
                    L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                    ts(builder.use("out"), builder.field(builder.use("gb"), "sql")),
                ),
            ),
            builder.match_of(
                g("having"),
                "hv",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        ts(builder.use("out"), "having"),
                        builder.let("hpath", pp(pth, "Having")),
                        builder.let("hb", L.build(c, builder.use("hpath"), builder.use("scope"), builder.use("hv"))),
                        L.call(
                            "check_bool",
                            builder.tuple(c, builder.use("hpath"), builder.field(builder.use("hb"), "type")),
                        ),
                        ts(builder.use("out"), builder.field(builder.use("hb"), "sql")),
                    ),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(g("junction"))),
                ts(
                    builder.use("out"),
                    L.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junction"))),
                ),
            ),
            builder.let("order_scope", L.call("scope_clone", builder.use("scope"))),
            L.each(
                builder.use("out_type"),
                "ot",
                L.if_(
                    L.not_(L.eq(builder.field(builder.use("ot"), "binding", "id"), L.s(""))),
                    L.call(
                        "scope_put",
                        builder.tuple(
                            builder.use("order_scope"),
                            L.mk(
                                "binding",
                                entry("id", builder.field(builder.use("ot"), "binding", "id")),
                                entry("table_id", L.s("")),
                            ),
                            builder.field(builder.use("ot"), "type"),
                        ),
                    ),
                ),
            ),
            order_clause(L, builder.use("out"), c, pth, g("order"), builder.use("order_scope"), "Order by "),
            *[
                builder.match_of(
                    g(clause),
                    "lo",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("out"), clause),
                            builder.let("lpath", pp(pth, clause)),
                            builder.let(
                                "lb", L.build(c, builder.use("lpath"), builder.use("scope"), builder.use("lo"))
                            ),
                            builder.match_of(
                                L.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        L.g(c, "errs"), builder.use("lpath"), builder.field(builder.use("lb"), "type")
                                    ),
                                ),
                                "lt",
                                builder.sequence(),
                                (
                                    "some",
                                    L.if_(
                                        L.or_(
                                            L.not_(
                                                L.is_tag(
                                                    builder.field(builder.use("lt"), "type", "type"),
                                                    ["any_int", "i16", "i32", "i64", "u32"],
                                                )
                                            ),
                                            builder.field(builder.use("lt"), "opt"),
                                        ),
                                        cerr(
                                            L,
                                            c,
                                            builder.use("lpath"),
                                            clause,
                                            " must be a non-optional integer, but the expression has type ",
                                            L.call("type_debug", builder.use("lt")),
                                        ),
                                    ),
                                ),
                            ),
                            ts(builder.use("out"), builder.field(builder.use("lb"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            L.ret(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    L.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)

    # ---- select_body.rs

    def sb_named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            builder.let("out", tok()),
            builder.let(
                "fields",
                L.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            L.val(
                                builder.let(
                                    "sb",
                                    L.call(
                                        "select_body_build_internal",
                                        builder.tuple(
                                            builder.use("js"),
                                            c,
                                            L.call("scope_new"),
                                            pp(pth, "From subselect"),
                                            L.var("res_count", "many"),
                                        ),
                                    ),
                                ),
                                ts(builder.use("out"), "("),
                                ts(builder.use("out"), builder.field(builder.use("sb"), "sql")),
                                ts(builder.use("out"), ")"),
                                builder.field(builder.use("sb"), "type"),
                            ),
                        ),
                        (
                            "table",
                            L.val(
                                L.if_(
                                    L.not_(has_table(L, c, builder.use("js"))),
                                    cerr(
                                        L,
                                        c,
                                        pp(pth, "From"),
                                        "No known table with id ",
                                        table_ref_debug(L, builder.use("js")),
                                    ),
                                    L.ret(L.empty_built()),
                                ),
                                builder.let("info", lookup_table(L, c, builder.use("js"))),
                                builder.let("tkey", builder.use("js")),
                                tid(builder.use("out"), L.g(builder.use("info"), "sql_name")),
                                table_fields(L, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                ts(builder.use("out"), builder.field(builder.use("js"), "name")),
                                ts(builder.use("out"), "("),
                                func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args")),
                                ts(builder.use("out"), ")"),
                                L.cond(
                                    L.eq(builder.field(builder.use("js"), "name"), L.s("rarray")),
                                    L.new_list(
                                        "bt",
                                        L.mk(
                                            "bt",
                                            entry(
                                                "binding",
                                                L.mk("binding", entry("id", L.s("value")), entry("table_id", L.s(""))),
                                            ),
                                            entry("type", L.simple_t("i32")),
                                        ),
                                    ),
                                    L.new_list("bt"),
                                ),
                            ),
                        ),
                    ],
                ),
            ),
            alias_fields(builder.field(src, "alias"), builder.use("fields"), builder.use("out"), None, None),
        ]

    L.func("sb_named_source_build", ("tup", "qctx", ("list", "str"), "sb_named_source"), "built", sb_named_source_build)

    def select_body_build_internal():
        q, c, inject, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3), L.a(4)

        def g(f):
            return L.g(q, "get_" + f)

        return [
            builder.let("src", L.call("sb_named_source_build", builder.tuple(c, pth, g("table")))),
            builder.let("scope", L.call("scope_clone", inject)),
            L.each(
                builder.field(builder.use("src"), "type"),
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
            builder.let("join_sqls", L.new_list("str")),
            L.cell("ji", L.int_(0)),
            L.each(
                g("join"),
                "j",
                builder.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                builder.let("jo", tok()),
                ts(
                    builder.use("jo"),
                    L.match(
                        builder.field(builder.use("j"), "type"), "_", [(k, L.s(v)) for k, v in SB_JOIN_SQL.items()]
                    ),
                ),
                ts(builder.use("jo"), "join"),
                builder.let(
                    "jb",
                    L.call(
                        "sb_named_source_build",
                        builder.tuple(c, builder.use("jpath"), builder.field(builder.use("j"), "source")),
                    ),
                ),
                ts(builder.use("jo"), builder.field(builder.use("jb"), "sql")),
                add_join_scope(
                    builder.use("scope"),
                    builder.field(builder.use("j"), "type"),
                    builder.field(builder.use("jb"), "type"),
                ),
                builder.match_of(
                    builder.field(builder.use("j"), "on"),
                    "on",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("jo"), "on"),
                            builder.let(
                                "onb", L.build(c, builder.use("jpath"), builder.use("scope"), builder.use("on"))
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(builder.use("join_sqls"), text(builder.use("jo"))),
            ),
            builder.let("out", tok()),
            ts(builder.use("out"), "select"),
            L.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let(
                "out_type",
                L.call(
                    "returning_values_build",
                    builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc),
                ),
            ),
            ts(builder.use("out"), "from"),
            ts(builder.use("out"), builder.field(builder.use("src"), "sql")),
            L.each(builder.use("join_sqls"), "js", ts(builder.use("out"), builder.use("js"))),
            where_clause(L, builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("group"))),
                ts(builder.use("out"), "group by"),
                L.cell("gi", L.int_(0)),
                L.each(
                    g("group"),
                    "gx",
                    builder.let("gpath", pp(pth, "Group by clause ", L.to_s(L.cv("gi")))),
                    L.if_(L.lt(L.int_(0), L.cv("gi")), ts(builder.use("out"), ",")),
                    L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                    builder.let("gb", L.build(c, builder.use("gpath"), builder.use("scope"), builder.use("gx"))),
                    ts(builder.use("out"), builder.field(builder.use("gb"), "sql")),
                ),
            ),
            order_clause(L, builder.use("out"), c, pth, g("order"), builder.use("scope"), "Order by clause "),
            *[
                builder.match_of(
                    g(clause),
                    "lo",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("out"), clause),
                            builder.let("lpath", pp(pth, label)),
                            builder.let(
                                "lb", L.build(c, builder.use("lpath"), builder.use("scope"), builder.use("lo"))
                            ),
                            L.drop(
                                L.call(
                                    "check_general_same",
                                    builder.tuple(
                                        c,
                                        builder.use("lpath"),
                                        builder.field(builder.use("lb"), "type"),
                                        L.one_bt(L.mk_type("i64")),
                                    ),
                                )
                            ),
                            ts(builder.use("out"), builder.field(builder.use("lb"), "sql")),
                        ),
                    ),
                )
                for clause, label in [("limit", "Limit"), ("offset", "Offset")]
            ],
            L.if_(
                L.lt(L.int_(0), L.len_(g("junctions"))),
                ts(
                    builder.use("out"),
                    L.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junctions"))),
                ),
            ),
            L.ret(built(builder.use("out_type"), text(builder.use("out")))),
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
        return builder.sequence(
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
                            entry("table_id", alias if alias is not None else tkey),
                        ),
                        builder.field(builder.use("tf"), "type"),
                    ),
                ),
            ),
        )

    def insert_intro(g):
        return [
            ts(builder.use("out"), "insert"),
            builder.match_of(
                g("on_conflict"),
                "oc",
                builder.sequence(),
                (
                    "some",
                    builder.match_of(
                        builder.use("oc"),
                        "_",
                        builder.sequence(),
                        *[(k, ts(builder.use("out"), v)) for k, v in CONFLICT_SQL.items()],
                    ),
                ),
            ),
            ts(builder.use("out"), "into"),
        ]

    def insert_conflict(c, pth, g, info, tfield):
        """The crate's conflict clause: a target-less `do_nothing` is the `or ignore` above."""
        return [
            builder.let(
                "conflict",
                L.match(
                    builder.use("oc"),
                    "ocv",
                    [
                        ("do_nothing", L.some(("list", "field_ref"), L.new_list("field_ref"))),
                        ("do_nothing_on", L.some(("list", "field_ref"), builder.use("ocv"))),
                        ("do_update", L.some(("list", "field_ref"), builder.field(builder.use("ocv"), "conflict"))),
                    ],
                    L.none(("list", "field_ref")),
                ),
            ),
            builder.let(
                "set",
                L.match(
                    builder.use("oc"),
                    "ocv",
                    [("do_update", L.some(("list", "set_pair"), builder.field(builder.use("ocv"), "set")))],
                    L.none(("list", "set_pair")),
                ),
            ),
            builder.match_of(
                builder.use("conflict"),
                "cf",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        *conflict_target(L, c, pth, g, tfield),
                        builder.match_of(
                            builder.use("set"),
                            "st",
                            None,
                            ("some", builder.sequence(*conflict_update(L, c, pth, g, info))),
                            ("none", ts(builder.use("out"), "do nothing")),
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
        return builder.match_of(
            L.g(q, "get_index_hint"),
            "ih",
            builder.sequence(),
            (
                "some",
                builder.match_of(
                    builder.use("ih"),
                    "ihn",
                    None,
                    ("indexed_by", builder.sequence(ts(out, "indexed by"), tid(out, builder.use("ihn")))),
                    ("not_indexed", ts(out, "not indexed")),
                ),
            ),
        )

    L.func(
        "update_build",
        ("tup", "update", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(L, lambda q: [index_hint(q, builder.use("out"))], partial(where_clause, L)),
    )

    L.func(
        "delete_build",
        ("tup", "delete", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            L,
            lambda q: [index_hint(q, builder.use("out"))],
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
                        ("select", L.call("select_build", builder.tuple(builder.use("qb"), L.a(1), L.a(2), L.a(3)))),
                        (
                            "select_body",
                            L.call(
                                "select_body_build_internal",
                                builder.tuple(builder.use("qb"), L.a(1), L.call("scope_new"), L.a(2), L.a(3)),
                            ),
                        ),
                        ("insert", L.call("insert_build", builder.tuple(builder.use("qb"), L.a(1), L.a(2), L.a(3)))),
                        ("update", L.call("update_build", builder.tuple(builder.use("qb"), L.a(1), L.a(2), L.a(3)))),
                        ("delete", L.call("delete_build", builder.tuple(builder.use("qb"), L.a(1), L.a(2), L.a(3)))),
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
            lambda: [L.push(L.inner("order"), L.mk("order_by", entry("expr", L.a(0)), entry("order", L.a(1))))],
        )
        L.method(
            obj,
            "orders",
            ("list", ("tup", "expr", "order")),
            None,
            lambda: [L.each(L.call("order_bys", builder.use("arg")), "o", L.push(L.inner("order"), builder.use("o")))],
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
                        L.mk("do_update", entry("conflict", field_refs(L, L.a(0))), entry("set", set_pairs(L, L.a(1)))),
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
            entry("alias", L.none("str")),
            entry("index_hint", L.none("index_hint")),
            entry("source", L.var("join_source", "table", L.g(t, "id"))),
        )

    def new_select(src):
        return new_defaulted(L, "select", src, SELECT_FIELDS)

    def new_select_body(src):
        return new_defaulted(L, "select_body", src, SELECT_BODY_FIELDS)

    L.func("new_select", "table", "select", lambda: [L.ret(new_select(table_source(builder.use("arg"))))])
    L.func("new_select_from", "named_source", "select", lambda: [L.ret(new_select(builder.use("arg")))])
    L.func(
        "new_select_body",
        "table",
        "select_body",
        lambda: [
            L.ret(
                new_select_body(
                    L.mk(
                        "sb_named_source",
                        entry("alias", L.none("str")),
                        entry("source", L.var("sb_join_source", "table", L.g(builder.use("arg"), "id"))),
                    )
                )
            )
        ],
    )
    L.func(
        "new_select_body_from", "sb_named_source", "select_body", lambda: [L.ret(new_select_body(builder.use("arg")))]
    )

    L.func(
        "new_insert",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "insert",
        lambda: [
            *dup_check(L, "insert", "key"),
            L.ret(
                L.new(
                    "insert",
                    entry("on_conflict", L.none("insert_conflict")),
                    entry("returning", L.new_list("returning")),
                    entry("source", L.var("insert_source", "values", set_pairs(L, L.a(1)))),
                    entry("table", L.g(L.a(0), "id")),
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
                    entry("alias", L.none("str")),
                    entry("from", L.new_list("named_source")),
                    entry("index_hint", L.none("index_hint")),
                    entry("returning", L.new_list("returning")),
                    entry("table", L.g(L.a(0), "id")),
                    entry("values", set_pairs(L, L.a(1))),
                    entry("where_", L.none("expr")),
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
                    entry("alias", L.none("str")),
                    entry("using", L.new_list("named_source")),
                    entry("index_hint", L.none("index_hint")),
                    entry("returning", L.new_list("returning")),
                    entry("table", L.g(builder.use("arg"), "id")),
                    entry("where_", L.none("expr")),
                    entry("with", L.none("with")),
                )
            )
        ],
    )
    for kind in ["delete", "insert", "select", "select_body", "update"]:
        L.func(
            "body_" + kind, kind, "query_body", lambda kind=kind: [L.ret(L.var("query_body", kind, builder.use("arg")))]
        )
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
                        entry("name", L.a(1)),
                        entry("body", L.var("query_body", kind, L.a(0))),
                        entry("res_count", L.a(2)),
                        entry("res_name", L.none("str")),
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
                        entry("name", L.a(1)),
                        entry("body", L.var("query_body", kind, L.a(0))),
                        entry("res_count", L.a(2)),
                        entry("res_name", L.some("str", L.a(3))),
                    )
                )
            ],
        )

    # named sources, joins, junctions, ctes
    L.func(
        "named_source",
        ("tup", "join_source", ("opt", "str"), ("opt", "index_hint")),
        "named_source",
        lambda: [
            L.ret(L.mk("named_source", entry("alias", L.a(1)), entry("index_hint", L.a(2)), entry("source", L.a(0))))
        ],
    )
    L.func("join_source_empty", "()", "join_source", lambda: [L.ret(L.var("join_source", "empty"))])
    L.func(
        "join_source_table",
        "table",
        "join_source",
        lambda: [L.ret(L.var("join_source", "table", L.g(builder.use("arg"), "id")))],
    )
    L.func(
        "join_source_table_id", "str", "join_source", lambda: [L.ret(L.var("join_source", "table", builder.use("arg")))]
    )
    L.func(
        "join_source_subsel",
        "select",
        "join_source",
        lambda: [L.ret(L.var("join_source", "subsel", builder.use("arg")))],
    )
    L.func(
        "join_source_func",
        ("tup", "str", ("list", "expr")),
        "join_source",
        lambda: [
            L.ret(L.var("join_source", "func", L.mk("func_source", entry("name", L.a(0)), entry("args", L.a(1)))))
        ],
    )
    L.func(
        "join_source_nested",
        ("tup", "named_source", ("list", "join")),
        "join_source",
        lambda: [
            L.ret(
                L.var("join_source", "nested_join", L.mk("nested_join", entry("base", L.a(0)), entry("joins", L.a(1))))
            )
        ],
    )
    L.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "expr")),
        "join",
        lambda: [L.ret(L.mk("join", entry("on", L.a(2)), entry("source", L.a(1)), entry("type", L.a(0))))],
    )
    L.func(
        "sb_named_source",
        ("tup", "sb_join_source", ("opt", "str")),
        "sb_named_source",
        lambda: [L.ret(L.mk("sb_named_source", entry("alias", L.a(1)), entry("source", L.a(0))))],
    )
    L.func(
        "sb_join_source_table",
        "table",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "table", L.g(builder.use("arg"), "id")))],
    )
    L.func(
        "sb_join_source_table_id",
        "str",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "table", builder.use("arg")))],
    )
    L.func(
        "sb_join_source_subsel",
        "select_body",
        "sb_join_source",
        lambda: [L.ret(L.var("sb_join_source", "subsel", builder.use("arg")))],
    )
    L.func(
        "sb_join_source_func",
        ("tup", "str", ("list", "expr")),
        "sb_join_source",
        lambda: [
            L.ret(L.var("sb_join_source", "func", L.mk("func_source", entry("name", L.a(0)), entry("args", L.a(1)))))
        ],
    )
    L.func(
        "sb_join",
        ("tup", "join_type", "sb_named_source", ("opt", "expr")),
        "sb_join",
        lambda: [L.ret(L.mk("sb_join", entry("on", L.a(2)), entry("source", L.a(1)), entry("type", L.a(0))))],
    )
    L.func(
        "junction",
        ("tup", "junction_op", "query_body"),
        "junction",
        lambda: [L.ret(L.mk("junction", entry("body", L.a(1)), entry("op", L.a(0))))],
    )
    L.func(
        "cte_new",
        ("tup", "str", "query_body"),
        "cte",
        lambda: [
            L.ret(
                L.new(
                    "cte",
                    entry("body", L.a(1)),
                    entry("body_junctions", L.new_list("junction")),
                    entry("columns", L.new_list("cte_column")),
                    entry("table_id", L.a(0)),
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
                L.mk(
                    "cte_column",
                    entry("field_id", L.a(0)),
                    entry("sql_name", L.a(0)),
                    entry("type", L.some("type", L.a(1))),
                ),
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
                L.mk(
                    "cte_column",
                    entry("field_id", builder.use("arg")),
                    entry("sql_name", builder.use("arg")),
                    entry("type", L.none("type")),
                ),
            )
        ],
    )
    pusher(L, "cte", "body_junction", "body_junctions", "junction")
    L.func(
        "with_new",
        ("tup", ("list", "cte"), "bool"),
        "with",
        lambda: [L.ret(L.mk("with", entry("ctes", L.a(0)), entry("recursive", L.a(1))))],
    )
    L.func(
        "insert_source_rows",
        ("tup", ("list", "field"), ("list", ("list", "expr"))),
        "insert_source",
        lambda: [
            L.ret(
                L.var(
                    "insert_source",
                    "rows",
                    L.mk("insert_rows", entry("columns", field_refs(L, L.a(0))), entry("rows", L.a(1))),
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
                    L.mk("insert_select", entry("columns", field_refs(L, L.a(0))), entry("select", L.a(1))),
                )
            )
        ],
    )
    L.func(
        "insert_conflict_do_nothing_on",
        ("list", "field"),
        "insert_conflict",
        lambda: [L.ret(L.var("insert_conflict", "do_nothing_on", field_refs(L, builder.use("arg"))))],
    )
    L.func("returning", ("tup", "expr", ("opt", "str")), "returning", lambda: [L.ret(returning(L, L.a(0), L.a(1)))])

    # ---- generate: queries against a version

    L.func(
        "version_tables_info",
        "version",
        ("map", "str", "table_info"),
        lambda: [
            builder.let("out", L.new_map("str", "table_info")),
            L.each(
                L.g(builder.use("arg"), "tables"),
                "t",
                builder.let("fis", L.new_list("field_info")),
                L.each(
                    L.g(builder.use("t"), "fields"),
                    "f",
                    L.push(
                        builder.use("fis"),
                        L.mk(
                            "field_info",
                            entry("field_id", L.g(builder.use("f"), "key")),
                            entry("sql_name", L.g(builder.use("f"), "id")),
                            entry("type", builder.field(L.g(builder.use("f"), "type"), "type")),
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("out"),
                    "put",
                    builder.tuple(
                        L.g(builder.use("t"), "id"),
                        L.new(
                            "table_info",
                            entry("sql_name", L.g(builder.use("t"), "id")),
                            entry("fields", builder.use("fis")),
                        ),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )

    L.func("build_query", ("tup", "version", "query"), "query_res", lambda: build_query(L))
    for kind in ["insert", "update", "delete"]:
        L.func(
            kind + "_build_migration",
            ("tup", kind, "version"),
            "str",
            lambda kind=kind: [
                builder.let(
                    "qc", L.call("qctx_new", builder.tuple(L.call("errs_new"), L.call("version_tables_info", L.a(1))))
                ),
                L.ret(
                    builder.field(
                        L.call(
                            kind + "_build",
                            builder.tuple(L.a(0), builder.use("qc"), L.new_list("str"), L.var("res_count", "none")),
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
            builder.let("f", L.a(3)),
            builder.let("ftype", builder.field(L.g(builder.use("f"), "type"), "type")),
            builder.let("tables", L.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    L.a(2),
                    L.new(
                        "table_info",
                        entry("sql_name", L.a(2)),
                        entry(
                            "fields",
                            L.new_list(
                                "field_info",
                                L.mk(
                                    "field_info",
                                    entry("field_id", L.g(builder.use("f"), "id")),
                                    entry("sql_name", L.g(builder.use("f"), "id")),
                                    entry("type", builder.use("ftype")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("qc", L.call("qctx_new", builder.tuple(L.g(L.a(0), "errs"), builder.use("tables")))),
            builder.let("res", L.build(builder.use("qc"), L.a(1), L.call("scope_new"), L.a(4))),
            L.call(
                "check_assignable",
                builder.tuple(
                    L.g(builder.use("qc"), "errs"),
                    L.a(1),
                    L.mk(
                        "type",
                        entry("arr", L.false()),
                        entry("opt", L.false()),
                        entry("type", builder.field(builder.use("ftype"), "type")),
                    ),
                    builder.field(builder.use("res"), "type"),
                    L.some("expr", L.a(4)),
                ),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(builder.use("qc"), "args"))),
                L.m(
                    L.g(builder.use("qc"), "errs"),
                    "err",
                    builder.tuple(
                        L.a(1),
                        L.cat(
                            "Default expressions must not have any parameters, but this has ",
                            L.to_s(L.len_(L.g(builder.use("qc"), "args"))),
                            " parameters",
                        ),
                    ),
                ),
            ),
            L.ret(builder.field(builder.use("res"), "sql")),
        ],
    )


def exports(L):
    from .sqlite_expr import BINOPS, LITS, ORDERS, PREFIX_OPS
    from .sqlite_schema import USER_PRIMS

    builder = L.builder

    def f(name):
        return builder.field(builder.use("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, f(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(L, f, t, group),
        *exports_schema(L, f, t, group, USER_PRIMS, lambda: [entry("rowid_field", f("table_rowid_field"))]),
        entry(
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
        entry(
            "expr",
            builder.record(
                entry("type", t("expr")),
                entry("view_type", t("expr_view")),
                *[entry(tag, f(tag)) for tag, _, _ in LITS],
                entry("lit_null", f("lit_null")),
                entry("lit_array", f("lit_array")),
                entry("paren", f("e_paren")),
                entry("param", f("e_param")),
                entry("field", f("e_field")),
                entry("field_ref", f("e_field_ref")),
                entry("bin_op", f("e_bin_op")),
                entry("bin_op_chain", f("e_bin_op_chain")),
                entry("prefix_op", f("e_prefix_op")),
                entry("between", f("e_between")),
                entry("call", f("e_call")),
                entry("call_type", t("e_call")),
                entry("case", f("e_case")),
                entry("cast", f("e_cast")),
                entry("collate", f("e_collate")),
                entry("exists", f("e_exists")),
                entry("select", f("e_select")),
                entry("like", f("e_like")),
                entry("window", f("e_window")),
                entry("window_frame", f("window_frame")),
                entry("fixed_offset", f("fixed_offset")),
                entry("order_by_type", t("order_by")),
                entry("and", f("expr_and")),
                entry("or", f("expr_or")),
                entry("field_param", f("field_param")),
                entry("field_eq", f("expr_field_eq")),
                entry("field_gt", f("expr_field_gt")),
                entry("field_gte", f("expr_field_gte")),
                entry("field_lt", f("expr_field_lt")),
                entry("field_lte", f("expr_field_lte")),
                entry("set_field", f("set_field")),
            ),
        ),
        *exports_ops(L, f, t, group, BINOPS, ORDERS, PREFIX_OPS),
        *exports_frames(L, f, t, group),
        entry(
            "fns",
            builder.record(
                *[
                    entry(n, f("fn_" + n))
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
                entry("as_utc", f("as_utc")),
                entry("opt", group("fn_opt", ["never", "any_arg", "always"])),
                entry("compute_type", t("compute_type")),
                entry("compute_type_const", f("compute_type_const")),
                entry("ctx_type", t("qctx")),
                entry("bt_type", t("bt")),
                entry("binding_type", t("binding")),
                entry("assert_scalar", f("assert_scalar")),
                entry("check_general_same_type", f("check_general_same_type")),
            ),
        ),
        entry(
            "res_count",
            builder.record(
                entry("type", t("res_count")),
                *[entry(tag, f("res_count_" + tag)) for tag in ["many", "maybe_one", "none", "one"]],
            ),
        ),
        entry(
            "select",
            builder.record(
                entry("type", t("select")),
                entry("new", f("new_select")),
                entry("new_from", f("new_select_from")),
                entry("build_query", f("select_build_query")),
                entry("build_query_named_res", f("select_build_query_named_res")),
                entry("body", f("body_select")),
            ),
        ),
        *exports_select_body(L, f, t, group),
        entry(
            "insert_conflict",
            builder.record(
                *[
                    entry(tag, f("insert_conflict_" + tag))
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
        entry(
            "insert_source",
            builder.record(entry("rows", f("insert_source_rows")), entry("select", f("insert_source_select"))),
        ),
        entry(
            "index_hint",
            builder.record(
                entry("indexed_by", f("index_hint_indexed_by")), entry("not_indexed", f("index_hint_not_indexed"))
            ),
        ),
        entry("join_type", group("join_type", ["cross", "full", "inner", "left", "right"])),
        entry(
            "source",
            builder.record(
                entry("named", f("named_source")),
                entry("empty", f("join_source_empty")),
                entry("table", f("join_source_table")),
                entry("table_id", f("join_source_table_id")),
                entry("subsel", f("join_source_subsel")),
                entry("func", f("join_source_func")),
                entry("nested", f("join_source_nested")),
                entry("join", f("join")),
                entry("sb_named", f("sb_named_source")),
                entry("sb_table", f("sb_join_source_table")),
                entry("sb_table_id", f("sb_join_source_table_id")),
                entry("sb_subsel", f("sb_join_source_subsel")),
                entry("sb_func", f("sb_join_source_func")),
                entry("sb_join", f("sb_join")),
                entry("join_type", t("join")),
                entry("sb_join_type", t("sb_join")),
                entry("named_type", t("named_source")),
                entry("sb_named_type", t("sb_named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(
                entry("new", f("junction")),
                *[
                    entry(tag, f("junction_op_" + tag))
                    for tag, _, _ in [("except", 0, 0), ("intersect", 0, 0), ("union", 0, 0), ("union_all", 0, 0)]
                ],
            ),
        ),
        *exports_tail(L, f, t, group),
        entry("index_hint_type", t("index_hint")),
        *exports_results(L, f, t, group),
    )
