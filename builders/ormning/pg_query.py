"""good-ormning-pg.atz, query part: the statements of `pg/query/{select,select_body,insert,update,delete,utils}.rs`,
their builders (`pg/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query built against a
version yields its SQL text with `$N` parameters, the parameters (name and type, in placeholder order) and the result
columns. Also the field migration default (`pg/graph/field.rs` create)."""

from ..eco_mb import entry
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
    builder, mb = L.builder, L.module_builder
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(d)) for t, d in RES_COUNTS]))],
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
            builder.field(x, "type", "opt"),
            x,
            L.mk(
                "bt",
                entry("binding", builder.field(x, "binding")),
                entry(
                    "type",
                    L.mk(
                        "type",
                        entry("arr", L.false()),
                        entry("opt", L.true()),
                        entry("type", builder.field(x, "type", "type")),
                    ),
                ),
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
        return L.match(op, "_", [(t, L.s(s)) for t, s in JUNCTIONS])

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
                builder.let("jpath", pp(pth, "Junction ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                ts(builder.use("out"), junction_sql(builder.field(builder.use("j"), "op"))),
                builder.let(
                    "jb",
                    L.call(
                        "query_body_build",
                        builder.tuple(
                            builder.field(builder.use("j"), "body"), c, builder.use("jpath"), L.var("res_count", "many")
                        ),
                    ),
                ),
                L.drop(
                    L.call(
                        "check_general_same",
                        builder.tuple(c, builder.use("jpath"), base, builder.field(builder.use("jb"), "type")),
                    )
                ),
                ts(builder.use("out"), builder.field(builder.use("jb"), "sql")),
            ),
            L.ret(text(builder.use("out"))),
        ]

    L.func(
        "junction_build", ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "junction")), "str", junction_build
    )

    # ---- select.rs

    # The crate's per-join-type scope update (`select.rs`/`select_body.rs` `match je.type_`).
    def join_scope_add():
        scope, jt, nfs = L.a(0), L.a(1), L.a(2)

        def put(x):
            return L.call("scope_put", builder.tuple(scope, builder.field(x, "binding"), builder.field(x, "type")))

        return [
            L.match(
                jt,
                "_",
                [
                    ("inner", L.each(nfs, "nf", put(builder.use("nf")))),
                    ("cross", L.each(nfs, "nf", put(builder.use("nf")))),
                    ("left", L.each(nfs, "nf", put(join_opt_bt(builder.use("nf"))))),
                    (
                        "right",
                        builder.sequence(L.call("scope_opt_all", scope), L.each(nfs, "nf", put(builder.use("nf")))),
                    ),
                    (
                        "full",
                        builder.sequence(
                            L.call("scope_opt_all", scope), L.each(nfs, "nf", put(join_opt_bt(builder.use("nf"))))
                        ),
                    ),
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
        name = builder.field(fs, "name")

        def apath(i):
            return pp(pth, "Arg ", L.to_s(i))

        def scalar(i, k):
            """`assert_scalar` of arg `i`'s type, `k(t)` the statements on success; returns no columns on failure."""
            return builder.match_of(
                L.call("assert_scalar", builder.tuple(L.g(c, "errs"), apath(i), L.get(ats, i))),
                "t",
                None,
                ("none", L.ret(L.new_list("bt"))),
                ("some", builder.sequence(*k(builder.use("t")))),
            )

        return [
            builder.let("types", L.new_list("type")),
            L.ifel(
                L.eq(name, L.s("unnest")),
                [
                    L.range_(
                        L.len_(ats),
                        "ai",
                        scalar(
                            builder.use("ai"),
                            lambda t: [
                                L.if_(
                                    L.not_(builder.field(t, "arr")),
                                    cerr(
                                        L,
                                        c,
                                        apath(builder.use("ai")),
                                        "`unnest` arguments must be arrays, but got ",
                                        L.call("type_debug", t),
                                    ),
                                    L.ret(L.new_list("bt")),
                                ),
                                L.push(builder.use("types"), L.with_flag(t, "arr", L.false())),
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
                                        builder.use("types"),
                                        L.mk(
                                            "type",
                                            entry("arr", L.false()),
                                            entry("opt", L.false()),
                                            entry("type", builder.field(t, "type")),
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
            builder.let("names", L.new_list("str")),
            L.ifel(
                L.eq(L.len_(builder.use("types")), L.int_(1)),
                [L.push(builder.use("names"), L.match(alias, "al", [("some", builder.use("al")), ("none", name)]))],
                [L.range_(L.len_(builder.use("types")), "ni", L.push(builder.use("names"), name))],
            ),
            L.if_(
                builder.field(fs, "with_ordinality"),
                L.push(builder.use("types"), L.mk_type("i64")),
                L.push(builder.use("names"), L.s("ordinality")),
            ),
            builder.let("cols", builder.field(fs, "columns")),
            L.if_(
                L.lt(L.int_(0), L.len_(builder.use("cols"))),
                L.if_(
                    L.not_(L.is_some(alias)), cerr(L, c, pth, "Column aliases on a table function need a table alias")
                ),
                L.if_(
                    L.lt(L.len_(builder.use("names")), L.len_(builder.use("cols"))),
                    cerr(
                        L,
                        c,
                        pth,
                        "Table function ",
                        name,
                        " has ",
                        L.to_s(L.len_(builder.use("names"))),
                        " columns but ",
                        L.to_s(L.len_(builder.use("cols"))),
                        " aliases were given",
                    ),
                ),
                L.range_(
                    L.len_(builder.use("cols")),
                    "ci",
                    L.if_(
                        L.lt(builder.use("ci"), L.len_(builder.use("names"))),
                        L.lset(builder.use("names"), builder.use("ci"), L.get(builder.use("cols"), builder.use("ci"))),
                    ),
                ),
            ),
            builder.let("seen", L.new_list("str")),
            L.each(
                builder.use("names"),
                "n",
                L.ifel(
                    contains(L, builder.use("seen"), lambda x: x, builder.use("n")),
                    [
                        cerr(
                            L,
                            c,
                            pth,
                            "Table function ",
                            name,
                            " has multiple columns named ",
                            L.call("str_debug", builder.use("n")),
                            ", give them column aliases",
                        )
                    ],
                    [L.push(builder.use("seen"), builder.use("n"))],
                ),
            ),
            builder.let("out", L.new_list("bt")),
            L.range_(
                L.len_(builder.use("names")),
                "k",
                L.push(
                    builder.use("out"),
                    L.mk(
                        "bt",
                        entry(
                            "binding",
                            L.mk(
                                "binding",
                                entry("id", L.get(builder.use("names"), builder.use("k"))),
                                entry("table_id", name),
                            ),
                        ),
                        entry("type", L.get(builder.use("types"), builder.use("k"))),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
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
                builder.let(
                    "sb",
                    L.call(
                        "select_build",
                        builder.tuple(builder.use("js"), c, pp(pth, "From subselect"), L.var("res_count", "many")),
                    ),
                ),
                *([ts(builder.use("out"), "lateral")] if lateral else []),
                ts(builder.use("out"), "("),
                ts(builder.use("out"), builder.field(builder.use("sb"), "sql")),
                ts(builder.use("out"), ")"),
                builder.field(builder.use("sb"), "type"),
            )

        return [
            builder.let("out", tok()),
            builder.let("tkey", L.match(builder.field(src, "source"), "tk", [("table", builder.use("tk"))], L.s(""))),
            builder.let(
                "fields",
                L.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        ("subsel", subsel(False)),
                        ("lateral", subsel(True)),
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
                                table_fields(L, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            L.val(
                                tid(builder.use("out"), builder.field(builder.use("js"), "name")),
                                ts(builder.use("out"), "("),
                                builder.let("arg_types", L.new_list(("list", "bt"))),
                                L.cell("fai", L.int_(0)),
                                L.each(
                                    builder.field(builder.use("js"), "args"),
                                    "fa",
                                    L.if_(L.lt(L.int_(0), L.cv("fai")), ts(builder.use("out"), ",")),
                                    builder.let(
                                        "fab",
                                        L.build(
                                            c,
                                            pp(pth, "Arg ", L.to_s(L.cv("fai"))),
                                            L.call("scope_new"),
                                            builder.use("fa"),
                                        ),
                                    ),
                                    L.cset("fai", L.add(L.cv("fai"), L.int_(1))),
                                    L.push(builder.use("arg_types"), builder.field(builder.use("fab"), "type")),
                                    ts(builder.use("out"), builder.field(builder.use("fab"), "sql")),
                                ),
                                ts(builder.use("out"), ")"),
                                L.if_(
                                    builder.field(builder.use("js"), "with_ordinality"),
                                    ts(builder.use("out"), "with ordinality"),
                                ),
                                L.call(
                                    "func_source_fields",
                                    builder.tuple(
                                        c, pth, builder.use("js"), builder.field(src, "alias"), builder.use("arg_types")
                                    ),
                                ),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(src, "alias"),
                "al",
                None,
                ("none", L.ret(built(builder.use("fields"), text(builder.use("out"))))),
                (
                    "some",
                    builder.sequence(
                        ts(builder.use("out"), "as"),
                        tid(builder.use("out"), builder.use("al")),
                        builder.match_of(
                            builder.field(src, "source"),
                            "fsrc",
                            builder.sequence(),
                            (
                                "func",
                                L.if_(
                                    L.lt(L.int_(0), L.len_(builder.field(builder.use("fsrc"), "columns"))),
                                    ts(builder.use("out"), "("),
                                    L.cell("aci", L.int_(0)),
                                    L.each(
                                        builder.field(builder.use("fsrc"), "columns"),
                                        "ac",
                                        L.if_(L.lt(L.int_(0), L.cv("aci")), ts(builder.use("out"), ",")),
                                        L.cset("aci", L.add(L.cv("aci"), L.int_(1))),
                                        tid(builder.use("out"), builder.use("ac")),
                                    ),
                                    ts(builder.use("out"), ")"),
                                ),
                            ),
                            (
                                "table",
                                builder.call_method(
                                    L.g(c, "table_aliases"),
                                    "put",
                                    builder.tuple(builder.use("al"), builder.use("fsrc")),
                                ),
                            ),
                        ),
                        builder.let("aliased", L.new_list("bt")),
                        L.each(
                            builder.use("fields"),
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
                        L.ret(built(builder.use("aliased"), text(builder.use("out")))),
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
                builder.let("gpath", pp(pth, "Group by clause ", L.to_s(L.cv("gi")))),
                L.if_(L.lt(L.int_(0), L.cv("gi")), ts(out, ",")),
                L.cset("gi", L.add(L.cv("gi"), L.int_(1))),
                builder.let("gb", L.build(c, builder.use("gpath"), scope, builder.use("gx"))),
                ts(out, builder.field(builder.use("gb"), "sql")),
            ),
        )

    def source_and_joins(c, pth, src, joins, lateral):
        """Builds the source and the joins into `src` (built), `scope` and `join_sqls`; `lateral` pushes the scope so
        far as an outer scope while building a lateral or function join source (select only)."""
        return [
            builder.let("src", L.call("named_source_build", builder.tuple(c, pth, src))),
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
                joins,
                "j",
                builder.let("jpath", pp(pth, "Join ", L.to_s(L.cv("ji")))),
                L.cset("ji", L.add(L.cv("ji"), L.int_(1))),
                builder.let("jo", tok()),
                ts(builder.use("jo"), join_sql(builder.field(builder.use("j"), "type"))),
                ts(builder.use("jo"), "join"),
                *(
                    [
                        builder.let(
                            "lateral",
                            L.is_tag(builder.field(builder.use("j"), "source", "source"), ["lateral", "func"]),
                        ),
                        L.if_(
                            builder.use("lateral"), L.m(c, "push_outer", L.call("scope_clone", builder.use("scope")))
                        ),
                    ]
                    if lateral
                    else []
                ),
                builder.let(
                    "jb",
                    L.call(
                        "named_source_build",
                        builder.tuple(c, builder.use("jpath"), builder.field(builder.use("j"), "source")),
                    ),
                ),
                *([L.if_(builder.use("lateral"), L.m(c, "pop_outer", builder.tuple()))] if lateral else []),
                ts(builder.use("jo"), builder.field(builder.use("jb"), "sql")),
                L.call(
                    "join_scope_add",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("j"), "type"),
                        builder.field(builder.use("jb"), "type"),
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("j"), "on"),
                    "on",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("jo"), "on"),
                            *(
                                [
                                    builder.let(
                                        "onb",
                                        L.build(
                                            c, pp(builder.use("jpath"), "On"), builder.use("scope"), builder.use("on")
                                        ),
                                    ),
                                    L.call(
                                        "check_bool",
                                        builder.tuple(
                                            c, builder.use("jpath"), builder.field(builder.use("onb"), "type")
                                        ),
                                    ),
                                ]
                                if lateral
                                else [
                                    builder.let(
                                        "onb", L.build(c, builder.use("jpath"), builder.use("scope"), builder.use("on"))
                                    )
                                ]
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                L.push(builder.use("join_sqls"), text(builder.use("jo"))),
            ),
        ]

    # `check_count_type((ctx, path, clause, type))` (select.rs)
    L.func(
        "check_count_type",
        ("tup", "qctx", ("list", "str"), "str", ("list", "bt")),
        None,
        lambda: [
            builder.match_of(
                L.call("assert_scalar", builder.tuple(L.g(L.a(0), "errs"), L.a(1), L.a(3))),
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
                            L.a(0),
                            L.a(1),
                            L.a(2),
                            " must be a non-optional integer, but the expression has type ",
                            L.call("type_debug", builder.use("lt")),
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
            builder.let("out", tok()),
            builder.match_of(
                g("with"),
                "w",
                builder.sequence(),
                ("some", ts(builder.use("out"), L.call("with_build", builder.tuple(c, pth, builder.use("w"))))),
            ),
            builder.let("scope", L.call("scope_new")),
            *source_and_joins(c, pth, g("table"), g("join"), True),
            ts(builder.use("out"), "select"),
            L.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("distinct_on"))),
                ts(builder.use("out"), "distinct on ("),
                L.cell("di", L.int_(0)),
                L.each(
                    g("distinct_on"),
                    "dx",
                    L.if_(L.lt(L.int_(0), L.cv("di")), ts(builder.use("out"), ",")),
                    builder.let(
                        "db",
                        L.build(
                            c, pp(pth, "Distinct on ", L.to_s(L.cv("di"))), builder.use("scope"), builder.use("dx")
                        ),
                    ),
                    L.cset("di", L.add(L.cv("di"), L.int_(1))),
                    ts(builder.use("out"), builder.field(builder.use("db"), "sql")),
                ),
                ts(builder.use("out"), ")"),
            ),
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
            L.if_(
                L.not_(L.is_tag(builder.field(g("table"), "source"), ["empty"])),
                ts(builder.use("out"), "from"),
                ts(builder.use("out"), builder.field(builder.use("src"), "sql")),
                L.each(builder.use("join_sqls"), "js", ts(builder.use("out"), builder.use("js"))),
            ),
            where_clause(builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            group_clause(builder.use("out"), c, pth, g("group"), builder.use("scope")),
            checked_bool_clause(builder.use("out"), c, pth, "having", "Having", g("having"), builder.use("scope")),
            L.if_(
                L.lt(L.int_(0), L.len_(g("junctions"))),
                ts(
                    builder.use("out"),
                    L.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junctions"))),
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
            order_clause(L, builder.use("out"), c, pth, g("order"), builder.use("order_scope"), "Order by clause "),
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
                            L.call(
                                "check_count_type",
                                builder.tuple(
                                    c, builder.use("lpath"), L.s(clause), builder.field(builder.use("lb"), "type")
                                ),
                            ),
                            ts(builder.use("out"), builder.field(builder.use("lb"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            builder.match_of(
                g("fetch"),
                "fe",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        L.if_(L.is_some(g("limit")), cerr(L, c, pth, "A select can't have both `limit` and `fetch`")),
                        L.if_(
                            L.and_(builder.field(builder.use("fe"), "with_ties"), L.eq(L.len_(g("order")), L.int_(0))),
                            cerr(L, c, pth, "`fetch ... with ties` requires `order by`"),
                        ),
                        ts(builder.use("out"), "fetch first"),
                        builder.match_of(
                            builder.field(builder.use("fe"), "quantity"),
                            "fq",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(
                                    builder.let("fpath", pp(pth, "Fetch")),
                                    builder.let(
                                        "fb", L.build(c, builder.use("fpath"), builder.use("scope"), builder.use("fq"))
                                    ),
                                    L.call(
                                        "check_count_type",
                                        builder.tuple(
                                            c,
                                            builder.use("fpath"),
                                            L.s("fetch"),
                                            builder.field(builder.use("fb"), "type"),
                                        ),
                                    ),
                                    ts(builder.use("out"), builder.field(builder.use("fb"), "sql")),
                                ),
                            ),
                        ),
                        ts(
                            builder.use("out"),
                            L.cond(
                                builder.field(builder.use("fe"), "with_ties"), L.s("rows with ties"), L.s("rows only")
                            ),
                        ),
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
            builder.let("lock_sources", L.new_list("named_source", g("table"))),
            L.each(g("join"), "lj", L.push(builder.use("lock_sources"), builder.field(builder.use("lj"), "source"))),
            L.cell("lki", L.int_(0)),
            L.each(
                g("lock"),
                "lk",
                builder.let("lpath", pp(pth, "Lock ", L.to_s(L.cv("lki")))),
                L.cset("lki", L.add(L.cv("lki"), L.int_(1))),
                ts(
                    builder.use("out"),
                    L.match(
                        builder.field(builder.use("lk"), "strength"), "_", [(t, L.s(s)) for t, s in LOCK_STRENGTHS]
                    ),
                ),
                L.if_(
                    L.lt(L.int_(0), L.len_(builder.field(builder.use("lk"), "of"))),
                    ts(builder.use("out"), "of"),
                    L.cell("ofi", L.int_(0)),
                    L.each(
                        builder.field(builder.use("lk"), "of"),
                        "ofn",
                        L.if_(L.lt(L.int_(0), L.cv("ofi")), ts(builder.use("out"), ",")),
                        L.cset("ofi", L.add(L.cv("ofi"), L.int_(1))),
                        builder.match_of(
                            L.call(
                                "lock_source_sql_name",
                                builder.tuple(c, builder.use("lock_sources"), builder.use("ofn")),
                            ),
                            "lsn",
                            None,
                            ("some", tid(builder.use("out"), builder.use("lsn"))),
                            (
                                "none",
                                cerr(
                                    L,
                                    c,
                                    builder.use("lpath"),
                                    "Locked table ",
                                    L.call("str_debug", builder.use("ofn")),
                                    " isn't a source in this select",
                                ),
                            ),
                        ),
                    ),
                ),
                L.match(
                    builder.field(builder.use("lk"), "wait"),
                    "_",
                    [
                        ("nowait", ts(builder.use("out"), "nowait")),
                        ("skip_locked", ts(builder.use("out"), "skip locked")),
                    ],
                    builder.sequence(),
                ),
            ),
            L.ret(built(builder.use("out_type"), text(builder.use("out")))),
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
                builder.match_of(
                    builder.field(builder.use("ls"), "alias"),
                    "la",
                    None,
                    ("some", L.if_(L.eq(builder.use("la"), L.a(2)), L.ret(L.some("str", builder.use("la"))))),
                    (
                        "none",
                        builder.match_of(
                            builder.field(builder.use("ls"), "source"),
                            "lt",
                            builder.sequence(),
                            (
                                "table",
                                L.if_(
                                    L.eq(builder.use("lt"), L.a(2)),
                                    L.ret(
                                        L.cond(
                                            has_table(L, L.a(0), builder.use("lt")),
                                            L.some("str", L.g(lookup_table(L, L.a(0), builder.use("lt")), "sql_name")),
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
            builder.let("scope", L.call("scope_clone", inject)),
            *source_and_joins(c, pth, g("table"), g("join"), False),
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
            where_clause(builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            group_clause(builder.use("out"), c, pth, g("group"), builder.use("scope")),
            checked_bool_clause(builder.use("out"), c, pth, "having", "Having", g("having"), builder.use("scope")),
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

    def insert_intro(g):
        return [ts(builder.use("out"), "insert into")]

    def insert_conflict(c, pth, g, info, tfield):
        """`on conflict (...)`, the target required for `do update`."""
        return [
            builder.let(
                "cf",
                L.match(
                    builder.use("oc"),
                    "ocv",
                    [
                        ("do_nothing", L.new_list("field_ref")),
                        ("do_nothing_on", builder.use("ocv")),
                        ("do_update", builder.field(builder.use("ocv"), "conflict")),
                    ],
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
            *conflict_target(L, c, pth, g, tfield),
            builder.match_of(
                builder.use("set"),
                "st",
                None,
                (
                    "some",
                    builder.sequence(
                        L.if_(
                            L.eq(L.len_(builder.use("cf")), L.int_(0)),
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
                ("none", ts(builder.use("out"), "do nothing")),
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
    pusher(L, "update", "from", "from", "named_source")
    pusher(L, "delete", "using", "using", "named_source")
    setter(L, "delete", "with", "with", "with", lambda x: L.some("with", x))

    def table_source(t):
        """`pg/mod.rs` `new_select`/`new_select_body`: the table aliased by its own id."""
        return L.mk(
            "named_source",
            entry("alias", L.some("str", L.g(t, "id"))),
            entry("source", L.var("join_source", "table", L.g(t, "id"))),
        )

    def new_select(src):
        return new_defaulted(L, "select", src, SELECT_FIELDS)

    def new_select_body(src):
        return new_defaulted(L, "select_body", src, SELECT_BODY_FIELDS)

    L.func("new_select", "table", "select", lambda: [L.ret(new_select(table_source(builder.use("arg"))))])
    L.func("new_select_from", "named_source", "select", lambda: [L.ret(new_select(builder.use("arg")))])
    L.func(
        "new_select_body", "table", "select_body", lambda: [L.ret(new_select_body(table_source(builder.use("arg"))))]
    )
    L.func("new_select_body_from", "named_source", "select_body", lambda: [L.ret(new_select_body(builder.use("arg")))])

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
                    entry("returning", L.new_list("returning")),
                    entry("table", L.g(builder.use("arg"), "id")),
                    entry("where_", L.none("expr")),
                    entry("with", L.none("with")),
                )
            )
        ],
    )
    for kind in QUERY_KINDS:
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
        ("tup", "join_source", ("opt", "str")),
        "named_source",
        lambda: [L.ret(L.mk("named_source", entry("alias", L.a(1)), entry("source", L.a(0))))],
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
    for kind in ["subsel", "lateral"]:
        L.func(
            "join_source_" + kind,
            "select",
            "join_source",
            lambda kind=kind: [L.ret(L.var("join_source", kind, builder.use("arg")))],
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
                        entry("name", L.a(0)),
                        entry("args", L.a(1)),
                        entry("with_ordinality", L.a(2)),
                        entry("columns", L.a(3)),
                    ),
                )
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
    L.func(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [L.ret(L.mk("select_fetch", entry("quantity", L.a(0)), entry("with_ties", L.a(1))))],
    )
    L.func(
        "select_lock",
        ("tup", "lock_strength", ("list", "str"), "lock_wait"),
        "select_lock",
        lambda: [L.ret(L.mk("select_lock", entry("strength", L.a(0)), entry("of", L.a(1)), entry("wait", L.a(2))))],
    )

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
    from .pg_expr import BINOPS, JSON_KINDS, LITS, ORDERS, PREFIX_OPS
    from .pg_schema import PRIMS, USER_PRIMS

    builder = L.builder

    def f(name):
        return builder.field(builder.use("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, f(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(L, f, t, group),
        *exports_schema(L, f, t, group, USER_PRIMS, lambda: []),
        entry("prims", group("prim", PRIMS)),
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
                entry("tuple", f("e_tuple")),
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
                entry("is_json", f("e_is_json")),
                entry("window", f("e_window")),
                entry("window_frame", f("window_frame")),
                entry("fixed_offset", f("fixed_offset")),
                entry("order_by_type", t("order_by")),
                entry("and", f("expr_and")),
                entry("or", f("expr_or")),
                entry("field_param", f("field_param")),
                entry("field_eq", f("eq_field")),
                entry("field_gt", f("gt_field")),
                entry("field_gte", f("gte_field")),
                entry("field_lt", f("lt_field")),
                entry("field_lte", f("lte_field")),
                entry("set_field", f("set_field")),
            ),
        ),
        *exports_ops(L, f, t, group, BINOPS, ORDERS, PREFIX_OPS),
        entry("json_kind", group("json_kind", JSON_KINDS)),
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
                entry("type", t("res_count")), *[entry(tag, f("res_count_" + tag)) for tag, _ in RES_COUNTS]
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
                entry("fetch", f("select_fetch")),
                entry("lock", f("select_lock")),
                entry("lock_strength", group("lock_strength", [t_ for t_, _ in LOCK_STRENGTHS])),
                entry("lock_wait", group("lock_wait", LOCK_WAITS)),
            ),
        ),
        *exports_select_body(L, f, t, group),
        entry(
            "insert_conflict",
            builder.record(
                entry("do_nothing", f("insert_conflict_do_nothing")),
                entry("do_nothing_on", f("insert_conflict_do_nothing_on")),
            ),
        ),
        entry(
            "insert_source",
            builder.record(entry("rows", f("insert_source_rows")), entry("select", f("insert_source_select"))),
        ),
        entry("join_type", group("join_type", JOIN_TYPES)),
        entry(
            "source",
            builder.record(
                entry("named", f("named_source")),
                entry("empty", f("join_source_empty")),
                entry("table", f("join_source_table")),
                entry("table_id", f("join_source_table_id")),
                entry("subsel", f("join_source_subsel")),
                entry("lateral", f("join_source_lateral")),
                entry("func", f("join_source_func")),
                entry("join", f("join")),
                entry("join_type", t("join")),
                entry("named_type", t("named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(entry("new", f("junction")), *[entry(tag, f("junction_op_" + tag)) for tag, _ in JUNCTIONS]),
        ),
        *exports_tail(L, f, t, group),
        entry("json_kind_type", t("json_kind")),
        *exports_results(L, f, t, group),
    )
