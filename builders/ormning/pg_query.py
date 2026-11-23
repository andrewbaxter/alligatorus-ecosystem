"""good-ormning-pg.atz, query part: the statements of `pg/query/{select,select_body,insert,update,delete,utils}.rs`,
their builders (`pg/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query built against a
version yields its SQL text with `$N` parameters, the parameters (name and type, in placeholder order) and the result
columns. Also the field migration default (`pg/graph/field.rs` create)."""

from ..eco_mb import p
from . import query_common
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
    extra_sql_list,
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
)
from . import pg_expr
from .common import contains

JOIN_TYPES = ["cross", "full", "inner", "left", "right"]
JOIN_SQL = {"inner": "inner", "left": "left", "right": "right", "full": "full outer", "cross": "cross"}
JUNCTIONS = [
    ("except", "except"),
    ("except_all", "except all"),
    ("intersect", "intersect"),
    ("intersect_all", "intersect all"),
    ("union", "union"),
    ("union_all", "union all"),
]
RES_COUNTS = [("many", "Many"), ("maybe_one", "MaybeOne"), ("none", "None"), ("one", "One")]
LOCK_STRENGTHS = [("share", "for share"), ("update", "for update")]
LOCK_WAITS = ["nowait", "skip_locked", "wait"]
QUERY_KINDS = ["delete", "insert", "select", "select_body", "update"]


# the fields of a new `select` (`new_select`)
SELECT_FIELDS = [
    ("distinct", "false"),
    ("distinct_on", ("list", "expr")),
    ("fetch", ("opt", "select_fetch")),
    ("group", ("list", "expr")),
    ("having", ("opt", "expr")),
    ("join", ("list", "join")),
    ("junctions", ("list", "junction")),
    ("limit", ("opt", "expr")),
    ("lock", ("list", "select_lock")),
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
    ("having", ("opt", "expr")),
    ("join", ("list", "join")),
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
    pg_expr.declare(L)
    L.enum("res_count", [t for t, _ in RES_COUNTS])
    L.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    L.enum("join_type", JOIN_TYPES)
    L.record(
        "func_source",
        [("name", "str"), ("args", ("list", "expr")), ("with_ordinality", "bool"), ("columns", ("list", "str"))],
    )
    L.union(
        "join_source",
        [("empty", None), ("func", "func_source"), ("lateral", "select"), ("subsel", "select"), ("table", "str")],
    )
    L.record("named_source", [("alias", ("opt", "str")), ("source", "join_source")])
    L.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    L.enum("junction_op", [t for t, _ in JUNCTIONS])
    L.record("junction", [("body", "query_body"), ("op", "junction_op")])
    L.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    L.obj("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
    L.record("with", [("ctes", ("list", "cte")), ("recursive", "bool")])
    L.union("query_body", [(k, k) for k in QUERY_KINDS])
    L.record("set_pair", [("field", "field_ref"), ("value", "expr")])
    L.record("do_update", [("conflict", ("list", "field_ref")), ("set", ("list", "set_pair"))])
    L.union(
        "insert_conflict",
        [("do_nothing", None), ("do_nothing_on", ("list", "field_ref")), ("do_update", "do_update")],
    )
    L.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    L.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    L.union("insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))])
    L.record("select_fetch", [("quantity", ("opt", "expr")), ("with_ties", "bool")])
    L.enum("lock_strength", [t for t, _ in LOCK_STRENGTHS])
    L.enum("lock_wait", LOCK_WAITS)
    L.record("select_lock", [("strength", "lock_strength"), ("of", ("list", "str")), ("wait", "lock_wait")])
    L.obj(
        "select",
        [
            ("distinct", "bool"),
            ("distinct_on", ("list", "expr")),
            ("fetch", ("opt", "select_fetch")),
            ("group", ("list", "expr")),
            ("having", ("opt", "expr")),
            ("join", ("list", "join")),
            ("junctions", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("lock", ("list", "select_lock")),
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
            ("having", ("opt", "expr")),
            ("join", ("list", "join")),
            ("junctions", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("offset", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "named_source"),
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
    for name, tags in [
        ("join_type", JOIN_TYPES),
        ("junction_op", [t for t, _ in JUNCTIONS]),
        ("lock_strength", [t for t, _ in LOCK_STRENGTHS]),
        ("lock_wait", LOCK_WAITS),
    ]:
        for tag in tags:
            L.func(name + "_" + tag, "()", name, lambda name=name, tag=tag: [L.ret(L.var(name, tag))])
    L.func(
        "insert_conflict_do_nothing", "()", "insert_conflict", lambda: [L.ret(L.var("insert_conflict", "do_nothing"))]
    )

    tok, ts, tid, text, pp, built = L.tok, L.ts, L.tid, L.text, L.pp, L.built

    def field_ref_debug(x):
        return L.field_ref_debug(x)

    def join_opt_bt(x):
        """The crate's outer-join nullability (`select.rs` Left/Full): a non-optional type becomes optional and
        non-array, an optional one is kept."""
        return L.cond(
            e.fld(x, "type", "opt"),
            x,
            L.mk(
                "bt",
                p("binding", e.fld(x, "binding")),
                p("type", L.mk("type", p("arr", L.false()), p("opt", L.true()), p("type", e.fld(x, "type", "type")))),
            ),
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
        return L.match(op, "_", [(t, L.s(s)) for t, s in JUNCTIONS])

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
                e.call_m(
                    L.g(c, "tables"),
                    "put",
                    e.tup(e.v("ctid"), L.new("table_info", p("sql_name", e.v("ctid")), p("fields", e.v("fields")))),
                ),
                ts(e.v("out"), e.fld(e.v("bb"), "sql")),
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
                e.let("jpath", pp(pth, "Junction ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                ts(e.v("out"), junction_sql(e.fld(e.v("j"), "op"))),
                e.let(
                    "jb",
                    L.call(
                        "query_body_build",
                        e.tup(e.fld(e.v("j"), "body"), c, e.v("jpath"), L.var("res_count", "many")),
                    ),
                ),
                L.drop(L.call("check_general_same", e.tup(c, e.v("jpath"), base, e.fld(e.v("jb"), "type")))),
                ts(e.v("out"), e.fld(e.v("jb"), "sql")),
            ),
            L.ret(text(e.v("out"))),
        ]

    L.func(
        "junction_build", ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "junction")), "str", junction_build
    )

    # ---- select.rs

    # The crate's per-join-type scope update (`select.rs`/`select_body.rs` `match je.type_`).
    def join_scope_add():
        scope, jt, nfs = L.a(0), L.a(1), L.a(2)

        def put(x):
            return L.call("scope_put", e.tup(scope, e.fld(x, "binding"), e.fld(x, "type")))

        return [
            L.match(
                jt,
                "_",
                [
                    ("inner", L.each(nfs, "nf", put(e.v("nf")))),
                    ("cross", L.each(nfs, "nf", put(e.v("nf")))),
                    ("left", L.each(nfs, "nf", put(join_opt_bt(e.v("nf"))))),
                    ("right", e.seq(L.call("scope_opt_all", scope), L.each(nfs, "nf", put(e.v("nf"))))),
                    ("full", e.seq(L.call("scope_opt_all", scope), L.each(nfs, "nf", put(join_opt_bt(e.v("nf")))))),
                ],
            )
        ]

    L.func("join_scope_add", ("tup", "scope", "join_type", ("list", "bt")), None, join_scope_add)

    def join_sql(t):
        return L.match(t, "_", [(k, L.s(v)) for k, v in JOIN_SQL.items()])

    # The output columns of a table function source (`select.rs` `JoinSource::Func`, the `'fields` block):
    # `((ctx, path, func, alias, arg types))`.
    def func_source_fields():
        c, pth, fs, alias, ats = [L.a(i) for i in range(5)]
        name = e.fld(fs, "name")

        def apath(i):
            return pp(pth, "Arg ", L.to_s(i))

        def scalar(i, k):
            """`assert_scalar` of arg `i`'s type, `k(t)` the statements on success; returns no columns on failure."""
            return e.match_of(
                L.call("assert_scalar", e.tup(L.g(c, "errs"), apath(i), L.get(ats, i))),
                "t",
                None,
                ("none", L.ret(L.new_list("bt"))),
                ("some", e.seq(*k(e.v("t")))),
            )

        return [
            e.let("types", L.new_list("type")),
            L.ifel(
                L.eq(name, L.s("unnest")),
                [
                    L.range_(
                        L.len_(ats),
                        "ai",
                        scalar(
                            e.v("ai"),
                            lambda t: [
                                L.if_(
                                    L.not_(e.fld(t, "arr")),
                                    cerr(
                                        L,
                                        c,
                                        apath(e.v("ai")),
                                        "`unnest` arguments must be arrays, but got ",
                                        L.call("type_debug", t),
                                    ),
                                    L.ret(L.new_list("bt")),
                                ),
                                L.push(e.v("types"), L.with_flag(t, "arr", L.false())),
                            ],
                        ),
                    )
                ],
                [
                    L.ifel(
                        L.eq(name, L.s("generate_series")),
                        [
                            L.if_(
                                L.eq(L.len_(ats), L.int_(0)),
                                cerr(L, c, pth, "`generate_series` needs a start argument"),
                                L.ret(L.new_list("bt")),
                            ),
                            scalar(
                                L.int_(0),
                                lambda t: [
                                    L.push(
                                        e.v("types"),
                                        L.mk(
                                            "type",
                                            p("arr", L.false()),
                                            p("opt", L.false()),
                                            p("type", e.fld(t, "type")),
                                        ),
                                    )
                                ],
                            ),
                        ],
                        [
                            cerr(
                                L,
                                c,
                                pth,
                                "Unsupported table function ",
                                name,
                                ", its output columns aren't known (supported: unnest, generate_series)",
                            ),
                            L.ret(L.new_list("bt")),
                        ],
                    )
                ],
            ),
            e.let("names", L.new_list("str")),
            L.ifel(
                L.eq(L.len_(e.v("types")), L.int_(1)),
                [L.push(e.v("names"), L.match(alias, "al", [("some", e.v("al")), ("none", name)]))],
                [L.range_(L.len_(e.v("types")), "ni", L.push(e.v("names"), name))],
            ),
            L.if_(
                e.fld(fs, "with_ordinality"),
                L.push(e.v("types"), L.mk_type("i64")),
                L.push(e.v("names"), L.s("ordinality")),
            ),
            e.let("cols", e.fld(fs, "columns")),
            L.if_(
                L.lt(L.int_(0), L.len_(e.v("cols"))),
                L.if_(
                    L.not_(L.is_some(alias)), cerr(L, c, pth, "Column aliases on a table function need a table alias")
                ),
                L.if_(
                    L.lt(L.len_(e.v("names")), L.len_(e.v("cols"))),
                    cerr(
                        L,
                        c,
                        pth,
                        "Table function ",
                        name,
                        " has ",
                        L.to_s(L.len_(e.v("names"))),
                        " columns but ",
                        L.to_s(L.len_(e.v("cols"))),
                        " aliases were given",
                    ),
                ),
                L.range_(
                    L.len_(e.v("cols")),
                    "ci",
                    L.if_(
                        L.lt(e.v("ci"), L.len_(e.v("names"))),
                        L.lset(e.v("names"), e.v("ci"), L.get(e.v("cols"), e.v("ci"))),
                    ),
                ),
            ),
            e.let("seen", L.new_list("str")),
            L.each(
                e.v("names"),
                "n",
                L.ifel(
                    contains(L, e.v("seen"), lambda x: x, e.v("n")),
                    [
                        cerr(
                            L,
                            c,
                            pth,
                            "Table function ",
                            name,
                            " has multiple columns named ",
                            L.call("str_debug", e.v("n")),
                            ", give them column aliases",
                        )
                    ],
                    [L.push(e.v("seen"), e.v("n"))],
                ),
            ),
            e.let("out", L.new_list("bt")),
            L.range_(
                L.len_(e.v("names")),
                "k",
                L.push(
                    e.v("out"),
                    L.mk(
                        "bt",
                        p("binding", L.mk("binding", p("id", L.get(e.v("names"), e.v("k"))), p("table_id", name))),
                        p("type", L.get(e.v("types"), e.v("k"))),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ]

    L.func(
        "func_source_fields",
        ("tup", "qctx", ("list", "str"), "func_source", ("opt", "str"), ("list", ("list", "bt"))),
        ("list", "bt"),
        func_source_fields,
    )

    def named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)

        def subsel(lateral):
            return L.val(
                e.let(
                    "sb",
                    L.call("select_build", e.tup(e.v("js"), c, pp(pth, "From subselect"), L.var("res_count", "many"))),
                ),
                *([ts(e.v("out"), "lateral")] if lateral else []),
                ts(e.v("out"), "("),
                ts(e.v("out"), e.fld(e.v("sb"), "sql")),
                ts(e.v("out"), ")"),
                e.fld(e.v("sb"), "type"),
            )

        return [
            e.let("out", tok()),
            e.let("tkey", L.match(e.fld(src, "source"), "tk", [("table", e.v("tk"))], L.s(""))),
            e.let(
                "fields",
                L.match(
                    e.fld(src, "source"),
                    "js",
                    [
                        ("subsel", subsel(False)),
                        ("lateral", subsel(True)),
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
                                table_fields(L, e.v("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                tid(e.v("out"), e.fld(e.v("js"), "name")),
                                ts(e.v("out"), "("),
                                e.let("arg_types", L.new_list(("list", "bt"))),
                                L.cell("fai", L.int_(0)),
                                L.each(
                                    e.fld(e.v("js"), "args"),
                                    "fa",
                                    L.if_(L.lt(L.int_(0), L.cv("fai")), ts(e.v("out"), ",")),
                                    e.let(
                                        "fab",
                                        L.build(
                                            c, pp(pth, "Arg ", L.to_s(L.cv("fai"))), L.call("scope_new"), e.v("fa")
                                        ),
                                    ),
                                    L.cset("fai", L.add(L.cv("fai"), L.int_(1))),
                                    L.push(e.v("arg_types"), e.fld(e.v("fab"), "type")),
                                    ts(e.v("out"), e.fld(e.v("fab"), "sql")),
                                ),
                                ts(e.v("out"), ")"),
                                L.if_(e.fld(e.v("js"), "with_ordinality"), ts(e.v("out"), "with ordinality")),
                                L.call(
                                    "func_source_fields",
                                    e.tup(c, pth, e.v("js"), e.fld(src, "alias"), e.v("arg_types")),
                                ),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                    ],
                ),
            ),
            e.match_of(
                e.fld(src, "alias"),
                "al",
                None,
                ("none", L.ret(built(e.v("fields"), text(e.v("out"))))),
                (
                    "some",
                    e.seq(
                        ts(e.v("out"), "as"),
                        tid(e.v("out"), e.v("al")),
                        e.match_of(
                            e.fld(src, "source"),
                            "fsrc",
                            e.seq(),
                            (
                                "func",
                                L.if_(
                                    L.lt(L.int_(0), L.len_(e.fld(e.v("fsrc"), "columns"))),
                                    ts(e.v("out"), "("),
                                    L.cell("aci", L.int_(0)),
                                    L.each(
                                        e.fld(e.v("fsrc"), "columns"),
                                        "ac",
                                        L.if_(L.lt(L.int_(0), L.cv("aci")), ts(e.v("out"), ",")),
                                        L.cset("aci", L.add(L.cv("aci"), L.int_(1))),
                                        tid(e.v("out"), e.v("ac")),
                                    ),
                                    ts(e.v("out"), ")"),
                                ),
                            ),
                            (
                                "table",
                                e.call_m(L.g(c, "table_aliases"), "put", e.tup(e.v("al"), e.v("fsrc"))),
                            ),
                        ),
                        e.let("aliased", L.new_list("bt")),
                        L.each(
                            e.v("fields"),
                            "af",
                            L.push(
                                e.v("aliased"),
                                L.mk(
                                    "bt",
                                    p(
                                        "binding",
                                        L.mk(
                                            "binding",
                                            p("id", e.fld(e.v("af"), "binding", "id")),
                                            p("table_id", e.v("al")),
                                        ),
                                    ),
                                    p("type", e.fld(e.v("af"), "type")),
                                ),
                            ),
                        ),
                        L.ret(built(e.v("aliased"), text(e.v("out")))),
                    ),
                ),
            ),
        ]

    L.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def checked_bool_clause(out, c, pth, clause, seg, x, scope):
        return query_common.checked_bool_clause(L, ("cx", "cpath", "cb"), out, c, pth, clause, seg, x, scope)

    def where_clause(out, c, pth, where, scope):
        return checked_bool_clause(out, c, pth, "where", "Where", where, scope)

    def group_clause(out, c, pth, group, scope):
        return L.if_(
            L.lt(L.int_(0), L.len_(group)),
            ts(out, "group by"),
            L.cell("gi", L.int_(0)),
            L.each(
                group,
                "gx",
                e.let("gpath", pp(pth, "Group by clause ", L.to_s(L.cv("gi")))),
                L.if_(L.lt(L.int_(0), L.cv("gi")), ts(out, ",")),
                L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                e.let("gb", L.build(c, e.v("gpath"), scope, e.v("gx"))),
                ts(out, e.fld(e.v("gb"), "sql")),
            ),
        )

    def source_and_joins(c, pth, src, joins, lateral):
        """Builds the source and the joins into `src` (built), `scope` and `join_sqls`; `lateral` pushes the scope so
        far as an outer scope while building a lateral or function join source (select only)."""
        return [
            e.let("src", L.call("named_source_build", e.tup(c, pth, src))),
            L.each(
                e.fld(e.v("src"), "type"),
                "sf",
                L.call("scope_put", e.tup(e.v("scope"), e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type"))),
            ),
            e.let("join_sqls", L.new_list("str")),
            L.cell("ji", L.int_(0)),
            L.each(
                joins,
                "j",
                e.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                e.let("jo", tok()),
                ts(e.v("jo"), join_sql(e.fld(e.v("j"), "type"))),
                ts(e.v("jo"), "join"),
                *(
                    [
                        e.let("lateral", L.is_tag(e.fld(e.v("j"), "source", "source"), ["lateral", "func"])),
                        L.if_(e.v("lateral"), L.m(c, "push_outer", L.call("scope_clone", e.v("scope")))),
                    ]
                    if lateral
                    else []
                ),
                e.let("jb", L.call("named_source_build", e.tup(c, e.v("jpath"), e.fld(e.v("j"), "source")))),
                *([L.if_(e.v("lateral"), L.m(c, "pop_outer", e.tup()))] if lateral else []),
                ts(e.v("jo"), e.fld(e.v("jb"), "sql")),
                L.call("join_scope_add", e.tup(e.v("scope"), e.fld(e.v("j"), "type"), e.fld(e.v("jb"), "type"))),
                e.match_of(
                    e.fld(e.v("j"), "on"),
                    "on",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            ts(e.v("jo"), "on"),
                            *(
                                [
                                    e.let("onb", L.build(c, pp(e.v("jpath"), "On"), e.v("scope"), e.v("on"))),
                                    L.call("check_bool", e.tup(c, e.v("jpath"), e.fld(e.v("onb"), "type"))),
                                ]
                                if lateral
                                else [e.let("onb", L.build(c, e.v("jpath"), e.v("scope"), e.v("on")))]
                            ),
                            ts(e.v("jo"), e.fld(e.v("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(e.v("join_sqls"), text(e.v("jo"))),
            ),
        ]

    # `check_count_type((ctx, path, clause, type))` (select.rs)
    L.func(
        "check_count_type",
        ("tup", "qctx", ("list", "str"), "str", ("list", "bt")),
        None,
        lambda: [
            e.match_of(
                L.call("assert_scalar", e.tup(L.g(L.a(0), "errs"), L.a(1), L.a(3))),
                "lt",
                e.seq(),
                (
                    "some",
                    L.if_(
                        L.or_(
                            L.not_(L.is_tag(e.fld(e.v("lt"), "type", "type"), ["any_int", "i16", "i32", "i64", "u32"])),
                            e.fld(e.v("lt"), "opt"),
                        ),
                        cerr(
                            L,
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            " must be a non-optional integer, but the expression has type ",
                            L.call("type_debug", e.v("lt")),
                        ),
                    ),
                ),
            )
        ],
    )

    def select_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

        def g(f):
            return L.g(q, "get_" + f)

        return [
            e.let("out", tok()),
            e.match_of(
                g("with"), "w", e.seq(), ("some", ts(e.v("out"), L.call("with_build", e.tup(c, pth, e.v("w")))))
            ),
            e.let("scope", L.call("scope_new")),
            *source_and_joins(c, pth, g("table"), g("join"), True),
            ts(e.v("out"), "select"),
            L.if_(g("distinct"), ts(e.v("out"), "distinct")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("distinct_on"))),
                ts(e.v("out"), "distinct on ("),
                L.cell("di", L.int_(0)),
                L.each(
                    g("distinct_on"),
                    "dx",
                    L.if_(L.lt(L.int_(0), L.cv("di")), ts(e.v("out"), ",")),
                    e.let("db", L.build(c, pp(pth, "Distinct on ", L.to_s(L.cv("di"))), e.v("scope"), e.v("dx"))),
                    L.cset("di", L.add(L.cv("di"), L.int_(1))),
                    ts(e.v("out"), e.fld(e.v("db"), "sql")),
                ),
                ts(e.v("out"), ")"),
            ),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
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
            where_clause(e.v("out"), c, pth, g("where_"), e.v("scope")),
            group_clause(e.v("out"), c, pth, g("group"), e.v("scope")),
            checked_bool_clause(e.v("out"), c, pth, "having", "Having", g("having"), e.v("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("junctions"))),
                ts(e.v("out"), L.call("junction_build", e.tup(c, pth, e.v("out_type"), g("junctions")))),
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
            order_clause(L, e.v("out"), c, pth, g("order"), e.v("order_scope"), "Order by clause "),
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
                            L.call("check_count_type", e.tup(c, e.v("lpath"), L.s(clause), e.fld(e.v("lb"), "type"))),
                            ts(e.v("out"), e.fld(e.v("lb"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            e.match_of(
                g("fetch"),
                "fe",
                e.seq(),
                (
                    "some",
                    e.seq(
                        L.if_(L.is_some(g("limit")), cerr(L, c, pth, "A select can't have both `limit` and `fetch`")),
                        L.if_(
                            L.and_(e.fld(e.v("fe"), "with_ties"), L.eq(L.len_(g("order")), L.int_(0))),
                            cerr(L, c, pth, "`fetch ... with ties` requires `order by`"),
                        ),
                        ts(e.v("out"), "fetch first"),
                        e.match_of(
                            e.fld(e.v("fe"), "quantity"),
                            "fq",
                            e.seq(),
                            (
                                "some",
                                e.seq(
                                    e.let("fpath", pp(pth, "Fetch")),
                                    e.let("fb", L.build(c, e.v("fpath"), e.v("scope"), e.v("fq"))),
                                    L.call(
                                        "check_count_type",
                                        e.tup(c, e.v("fpath"), L.s("fetch"), e.fld(e.v("fb"), "type")),
                                    ),
                                    ts(e.v("out"), e.fld(e.v("fb"), "sql")),
                                ),
                            ),
                        ),
                        ts(e.v("out"), L.cond(e.fld(e.v("fe"), "with_ties"), L.s("rows with ties"), L.s("rows only"))),
                    ),
                ),
            ),
            L.if_(
                L.and_(
                    L.lt(L.int_(0), L.len_(g("lock"))),
                    L.or_(
                        g("distinct"),
                        L.lt(L.int_(0), L.len_(g("distinct_on"))),
                        L.lt(L.int_(0), L.len_(g("group"))),
                        L.is_some(g("having")),
                        L.lt(L.int_(0), L.len_(g("junctions"))),
                    ),
                ),
                cerr(L, c, pth, "Row locks can't be used with `distinct`, `group by`, `having`, or set operations"),
            ),
            e.let("lock_sources", L.new_list("named_source", g("table"))),
            L.each(g("join"), "lj", L.push(e.v("lock_sources"), e.fld(e.v("lj"), "source"))),
            L.cell("lki", L.int_(0)),
            L.each(
                g("lock"),
                "lk",
                e.let("lpath", pp(pth, "Lock ", L.to_s(L.cv("lki")))),
                L.cset("lki", L.add(L.cv("lki"), L.int_(1))),
                ts(
                    e.v("out"),
                    L.match(e.fld(e.v("lk"), "strength"), "_", [(t, L.s(s)) for t, s in LOCK_STRENGTHS]),
                ),
                L.if_(
                    L.lt(L.int_(0), L.len_(e.fld(e.v("lk"), "of"))),
                    ts(e.v("out"), "of"),
                    L.cell("ofi", L.int_(0)),
                    L.each(
                        e.fld(e.v("lk"), "of"),
                        "ofn",
                        L.if_(L.lt(L.int_(0), L.cv("ofi")), ts(e.v("out"), ",")),
                        L.cset("ofi", L.add(L.cv("ofi"), L.int_(1))),
                        e.match_of(
                            L.call("lock_source_sql_name", e.tup(c, e.v("lock_sources"), e.v("ofn"))),
                            "lsn",
                            None,
                            ("some", tid(e.v("out"), e.v("lsn"))),
                            (
                                "none",
                                cerr(
                                    L,
                                    c,
                                    e.v("lpath"),
                                    "Locked table ",
                                    L.call("str_debug", e.v("ofn")),
                                    " isn't a source in this select",
                                ),
                            ),
                        ),
                    ),
                ),
                L.match(
                    e.fld(e.v("lk"), "wait"),
                    "_",
                    [("nowait", ts(e.v("out"), "nowait")), ("skip_locked", ts(e.v("out"), "skip locked"))],
                    e.seq(),
                ),
            ),
            L.ret(built(e.v("out_type"), text(e.v("out")))),
        ]

    # The SQL name a `for ... of NAME` lock refers to: the first source aliased NAME (its alias), or the first
    # unaliased table source with id NAME (its SQL name, if the table is known).
    L.func(
        "lock_source_sql_name",
        ("tup", "qctx", ("list", "named_source"), "str"),
        ("opt", "str"),
        lambda: [
            L.each(
                L.a(1),
                "ls",
                e.match_of(
                    e.fld(e.v("ls"), "alias"),
                    "la",
                    None,
                    ("some", L.if_(L.eq(e.v("la"), L.a(2)), L.ret(L.some("str", e.v("la"))))),
                    (
                        "none",
                        e.match_of(
                            e.fld(e.v("ls"), "source"),
                            "lt",
                            e.seq(),
                            (
                                "table",
                                L.if_(
                                    L.eq(e.v("lt"), L.a(2)),
                                    L.ret(
                                        L.cond(
                                            has_table(L, L.a(0), e.v("lt")),
                                            L.some("str", L.g(lookup_table(L, L.a(0), e.v("lt")), "sql_name")),
                                            L.none("str"),
                                        )
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(L.none("str")),
        ],
    )

    L.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)

    # ---- select_body.rs

    def select_body_build_internal():
        q, c, inject, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3), L.a(4)

        def g(f):
            return L.g(q, "get_" + f)

        return [
            e.let("scope", L.call("scope_clone", inject)),
            *source_and_joins(c, pth, g("table"), g("join"), False),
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
            where_clause(e.v("out"), c, pth, g("where_"), e.v("scope")),
            group_clause(e.v("out"), c, pth, g("group"), e.v("scope")),
            checked_bool_clause(e.v("out"), c, pth, "having", "Having", g("having"), e.v("scope")),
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

    def insert_intro(g):
        return [ts(e.v("out"), "insert into")]

    def insert_conflict(c, pth, g, info, tfield):
        """`on conflict (...)`, the target required for `do update`."""
        return [
            e.let(
                "cf",
                L.match(
                    e.v("oc"),
                    "ocv",
                    [
                        ("do_nothing", L.new_list("field_ref")),
                        ("do_nothing_on", e.v("ocv")),
                        ("do_update", e.fld(e.v("ocv"), "conflict")),
                    ],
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
            *conflict_target(L, c, pth, g, tfield),
            e.match_of(
                e.v("set"),
                "st",
                None,
                (
                    "some",
                    e.seq(
                        L.if_(
                            L.eq(L.len_(e.v("cf")), L.int_(0)),
                            cerr(
                                L,
                                c,
                                pth,
                                "PostgreSQL requires a conflict target (list of fields) for `on conflict do update`",
                            ),
                        ),
                        *conflict_update(L, c, pth, g, info),
                    ),
                ),
                ("none", ts(e.v("out"), "do nothing")),
            ),
        ]

    L.func(
        "insert_build",
        ("tup", "insert", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(L, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    L.func(
        "update_build",
        ("tup", "update", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(L, lambda q: [], where_clause),
    )

    L.func(
        "delete_build",
        ("tup", "delete", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(L, lambda q: [], lambda c, pth: extra_sql_list(L, "using", "ui"), where_clause),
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
        pusher(L, obj, "join", "join", "join")
        pusher(L, obj, "junction", "junctions", "junction")
        setter(L, obj, "having", "having", "expr", lambda x: L.some("expr", x))
    setter(L, "select", "with", "with", "with", lambda x: L.some("with", x))
    setter(L, "select", "distinct_on", "distinct_on", ("list", "expr"))
    setter(L, "select", "fetch", "fetch", "select_fetch", lambda x: L.some("select_fetch", x))
    pusher(L, "select", "lock", "lock", "select_lock")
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
    pusher(L, "update", "from", "from", "named_source")
    pusher(L, "delete", "using", "using", "named_source")
    setter(L, "delete", "with", "with", "with", lambda x: L.some("with", x))

    def table_source(t):
        """`pg/mod.rs` `new_select`/`new_select_body`: the table aliased by its own id."""
        return L.mk(
            "named_source",
            p("alias", L.some("str", L.g(t, "id"))),
            p("source", L.var("join_source", "table", L.g(t, "id"))),
        )

    def new_select(src):
        return new_defaulted(L, "select", src, SELECT_FIELDS)

    def new_select_body(src):
        return new_defaulted(L, "select_body", src, SELECT_BODY_FIELDS)

    L.func("new_select", "table", "select", lambda: [L.ret(new_select(table_source(e.v("arg"))))])
    L.func("new_select_from", "named_source", "select", lambda: [L.ret(new_select(e.v("arg")))])
    L.func("new_select_body", "table", "select_body", lambda: [L.ret(new_select_body(table_source(e.v("arg"))))])
    L.func("new_select_body_from", "named_source", "select_body", lambda: [L.ret(new_select_body(e.v("arg")))])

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
                    p("returning", L.new_list("returning")),
                    p("table", L.g(e.v("arg"), "id")),
                    p("where_", L.none("expr")),
                    p("with", L.none("with")),
                )
            )
        ],
    )
    for kind in QUERY_KINDS:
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
        ("tup", "join_source", ("opt", "str")),
        "named_source",
        lambda: [L.ret(L.mk("named_source", p("alias", L.a(1)), p("source", L.a(0))))],
    )
    L.func("join_source_empty", "()", "join_source", lambda: [L.ret(L.var("join_source", "empty"))])
    L.func(
        "join_source_table",
        "table",
        "join_source",
        lambda: [L.ret(L.var("join_source", "table", L.g(e.v("arg"), "id")))],
    )
    L.func("join_source_table_id", "str", "join_source", lambda: [L.ret(L.var("join_source", "table", e.v("arg")))])
    for kind in ["subsel", "lateral"]:
        L.func(
            "join_source_" + kind,
            "select",
            "join_source",
            lambda kind=kind: [L.ret(L.var("join_source", kind, e.v("arg")))],
        )
    L.func(
        "join_source_func",
        ("tup", "str", ("list", "expr"), "bool", ("list", "str")),
        "join_source",
        lambda: [
            L.ret(
                L.var(
                    "join_source",
                    "func",
                    L.mk(
                        "func_source",
                        p("name", L.a(0)),
                        p("args", L.a(1)),
                        p("with_ordinality", L.a(2)),
                        p("columns", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "expr")),
        "join",
        lambda: [L.ret(L.mk("join", p("on", L.a(2)), p("source", L.a(1)), p("type", L.a(0))))],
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
    L.func(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [L.ret(L.mk("select_fetch", p("quantity", L.a(0)), p("with_ties", L.a(1))))],
    )
    L.func(
        "select_lock",
        ("tup", "lock_strength", ("list", "str"), "lock_wait"),
        "select_lock",
        lambda: [L.ret(L.mk("select_lock", p("strength", L.a(0)), p("of", L.a(1)), p("wait", L.a(2))))],
    )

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
    from .pg_expr import BINOPS, JSON_KINDS, LITS, ORDERS, PREFIX_OPS
    from .pg_schema import PRIMS, USER_PRIMS

    e = L.e

    def f(name):
        return e.fld(e.v("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return e.rec(*[p(tag, f(prefix + "_" + tag)) for tag in tags])

    return e.rec(
        *exports_version(L, f, t, group),
        *exports_schema(L, f, t, group, USER_PRIMS, lambda: []),
        p("prims", group("prim", PRIMS)),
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
                p("tuple", f("e_tuple")),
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
                p("is_json", f("e_is_json")),
                p("window", f("e_window")),
                p("window_frame", f("window_frame")),
                p("fixed_offset", f("fixed_offset")),
                p("order_by_type", t("order_by")),
                p("and", f("expr_and")),
                p("or", f("expr_or")),
                p("field_param", f("field_param")),
                p("field_eq", f("eq_field")),
                p("field_gt", f("gt_field")),
                p("field_gte", f("gte_field")),
                p("field_lt", f("lt_field")),
                p("field_lte", f("lte_field")),
                p("set_field", f("set_field")),
            ),
        ),
        *exports_ops(L, f, t, group, BINOPS, ORDERS, PREFIX_OPS),
        p("json_kind", group("json_kind", JSON_KINDS)),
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
            e.rec(p("type", t("res_count")), *[p(tag, f("res_count_" + tag)) for tag, _ in RES_COUNTS]),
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
                p("fetch", f("select_fetch")),
                p("lock", f("select_lock")),
                p("lock_strength", group("lock_strength", [t_ for t_, _ in LOCK_STRENGTHS])),
                p("lock_wait", group("lock_wait", LOCK_WAITS)),
            ),
        ),
        *exports_select_body(L, f, t, group),
        p(
            "insert_conflict",
            e.rec(
                p("do_nothing", f("insert_conflict_do_nothing")),
                p("do_nothing_on", f("insert_conflict_do_nothing_on")),
            ),
        ),
        p("insert_source", e.rec(p("rows", f("insert_source_rows")), p("select", f("insert_source_select")))),
        p("join_type", group("join_type", JOIN_TYPES)),
        p(
            "source",
            e.rec(
                p("named", f("named_source")),
                p("empty", f("join_source_empty")),
                p("table", f("join_source_table")),
                p("table_id", f("join_source_table_id")),
                p("subsel", f("join_source_subsel")),
                p("lateral", f("join_source_lateral")),
                p("func", f("join_source_func")),
                p("join", f("join")),
                p("join_type", t("join")),
                p("named_type", t("named_source")),
            ),
        ),
        p("junction", e.rec(p("new", f("junction")), *[p(tag, f("junction_op_" + tag)) for tag, _ in JUNCTIONS])),
        *exports_tail(L, f, t, group),
        p("json_kind_type", t("json_kind")),
        *exports_results(L, f, t, group),
    )
