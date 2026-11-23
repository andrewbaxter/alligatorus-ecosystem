"""good-ormning-pg.atz, query part: the statements of `pg/query/{select,select_body,insert,update,delete,utils}.rs`,
their builders (`pg/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query built against a
version yields its SQL text with `$N` parameters, the parameters (name and type, in placeholder order) and the result
columns. Also the field migration default (`pg/graph/field.rs` create)."""

from ..eco_mb import entry
from . import query_common
from .query_common import (
    add_returns,
    build_query,
    context_error,
    conflict_target,
    conflict_update,
    delete_build,
    duplicate_check,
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


def declare(library):
    builder, module_builder = library.builder, library.module_builder
    pg_expr.declare(library)
    library.enum("res_count", [t for t, _ in RES_COUNTS])
    library.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    library.enum("join_type", JOIN_TYPES)
    library.record(
        "func_source",
        [("name", "str"), ("args", ("list", "expr")), ("with_ordinality", "bool"), ("columns", ("list", "str"))],
    )
    library.union(
        "join_source",
        [("empty", None), ("func", "func_source"), ("lateral", "select"), ("subsel", "select"), ("table", "str")],
    )
    library.record("named_source", [("alias", ("opt", "str")), ("source", "join_source")])
    library.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    library.enum("junction_op", [t for t, _ in JUNCTIONS])
    library.record("junction", [("body", "query_body"), ("op", "junction_op")])
    library.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    library.obj("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
    library.record("with", [("ctes", ("list", "cte")), ("recursive", "bool")])
    library.union("query_body", [(k, k) for k in QUERY_KINDS])
    library.record("set_pair", [("field", "field_ref"), ("value", "expr")])
    library.record("do_update", [("conflict", ("list", "field_ref")), ("set", ("list", "set_pair"))])
    library.union(
        "insert_conflict",
        [("do_nothing", None), ("do_nothing_on", ("list", "field_ref")), ("do_update", "do_update")],
    )
    library.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    library.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    library.union(
        "insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))]
    )
    library.record("select_fetch", [("quantity", ("opt", "expr")), ("with_ties", "bool")])
    library.enum("lock_strength", [t for t, _ in LOCK_STRENGTHS])
    library.enum("lock_wait", LOCK_WAITS)
    library.record("select_lock", [("strength", "lock_strength"), ("of", ("list", "str")), ("wait", "lock_wait")])
    library.obj(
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
    library.obj(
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
    library.obj(
        "insert",
        [
            ("on_conflict", ("opt", "insert_conflict")),
            ("returning", ("list", "returning")),
            ("source", "insert_source"),
            ("table", "str"),
        ],
        getter_prefix="get_",
    )
    library.obj(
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
    library.obj(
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
    library.record(
        "query", [("name", "str"), ("body", "query_body"), ("res_count", "res_count"), ("res_name", ("opt", "str"))]
    )
    library.record("column", [("name", "str"), ("type", "type")])
    library.record(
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
    library.union("query_res", [("ok", "query_out"), ("err", ("list", "str"))])

    for tag, _ in RES_COUNTS:
        library.func(
            "res_count_" + tag, "()", "res_count", lambda tag=tag: [library.ret(library.variant("res_count", tag))]
        )
    library.func(
        "res_count_debug",
        "res_count",
        "str",
        lambda: [library.ret(library.match(builder.use("arg"), "_", [(t, library.s(d)) for t, d in RES_COUNTS]))],
    )
    for name, tags in [
        ("join_type", JOIN_TYPES),
        ("junction_op", [t for t, _ in JUNCTIONS]),
        ("lock_strength", [t for t, _ in LOCK_STRENGTHS]),
        ("lock_wait", LOCK_WAITS),
    ]:
        for tag in tags:
            library.func(
                name + "_" + tag, "()", name, lambda name=name, tag=tag: [library.ret(library.variant(name, tag))]
            )
    library.func(
        "insert_conflict_do_nothing",
        "()",
        "insert_conflict",
        lambda: [library.ret(library.variant("insert_conflict", "do_nothing"))],
    )

    tok, ts, tid, text, pp, built = (
        library.new_tokens,
        library.tokens_push,
        library.tokens_push_identifier,
        library.text,
        library.path_push,
        library.built,
    )

    def field_ref_debug(x):
        return library.field_ref_debug(x)

    def join_opt_bt(x):
        """The crate's outer-join nullability (`select.rs` Left/Full): a non-optional type becomes optional and
        non-array, an optional one is kept."""
        return library.cond(
            builder.field(x, "type", "opt"),
            x,
            library.mk(
                "bt",
                entry("binding", builder.field(x, "binding")),
                entry(
                    "type",
                    library.mk(
                        "type",
                        entry("arr", library.false()),
                        entry("opt", library.true()),
                        entry("type", builder.field(x, "type", "type")),
                    ),
                ),
            ),
        )

    # ---- shared clause builders (utils.rs)

    rv_args = ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "returning"), "res_count")
    library.func("returning_values_build", rv_args, ("list", "bt"), lambda: returning_values(library))
    library.func(
        "returning_build",
        rv_args,
        ("list", "bt"),
        lambda: [
            library.if_(library.lt(library.int_(0), library.len_(library.a(4))), ts(library.a(3), "returning")),
            library.ret(library.call("returning_values_build", builder.tuple(*[library.a(i) for i in range(6)]))),
        ],
    )

    library.func(
        "set_build",
        ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "set_pair")),
        None,
        lambda: [
            ts(library.a(3), "set"),
            library.cell("i", library.int_(0)),
            library.each(
                library.a(4),
                "sp",
                builder.let("spath", pp(library.a(1), "Set field ", library.to_s(library.cv("i")))),
                library.if_(library.lt(library.int_(0), library.cv("i")), ts(library.a(3), ",")),
                library.cset("i", library.add(library.cv("i"), library.int_(1))),
                builder.match_of(
                    field_info_of(library, library.a(0), builder.field(builder.use("sp"), "field")),
                    "fi",
                    None,
                    (
                        "none",
                        context_error(
                            library,
                            library.a(0),
                            builder.use("spath"),
                            "Set field ",
                            field_ref_debug(builder.field(builder.use("sp"), "field")),
                            " is not known",
                        ),
                    ),
                    (
                        "some",
                        builder.sequence(
                            tid(library.a(3), builder.field(builder.use("fi"), "sql_name")),
                            ts(library.a(3), "="),
                            builder.let(
                                "vb",
                                library.build(
                                    library.a(0),
                                    builder.use("spath"),
                                    library.a(2),
                                    builder.field(builder.use("sp"), "value"),
                                ),
                            ),
                            library.call(
                                "check_assignable",
                                builder.tuple(
                                    library.g(library.a(0), "errs"),
                                    builder.use("spath"),
                                    builder.field(builder.use("fi"), "type"),
                                    builder.field(builder.use("vb"), "type"),
                                    library.some("expr", builder.field(builder.use("sp"), "value")),
                                ),
                            ),
                            ts(library.a(3), builder.field(builder.use("vb"), "sql")),
                        ),
                    ),
                ),
            ),
        ],
    )

    def junction_sql(op):
        return library.match(op, "_", [(t, library.s(s)) for t, s in JUNCTIONS])

    def with_build():
        c, pth, w = library.a(0), library.a(1), library.a(2)
        return [
            builder.let("out", tok()),
            ts(builder.use("out"), "with"),
            library.if_(builder.field(w, "recursive"), ts(builder.use("out"), "recursive")),
            library.cell("ci", library.int_(0)),
            library.each(
                builder.field(w, "ctes"),
                "cte",
                library.if_(library.lt(library.int_(0), library.cv("ci")), ts(builder.use("out"), ",")),
                builder.let("cpath", pp(pth, "CTE ", library.to_s(library.cv("ci")))),
                library.cset("ci", library.add(library.cv("ci"), library.int_(1))),
                builder.let("cols", library.g(builder.use("cte"), "columns")),
                builder.let("ctid", library.g(builder.use("cte"), "table_id")),
                tid(builder.use("out"), builder.use("ctid")),
                ts(builder.use("out"), "("),
                library.cell("coli", library.int_(0)),
                library.each(
                    builder.use("cols"),
                    "col",
                    library.if_(library.lt(library.int_(0), library.cv("coli")), ts(builder.use("out"), ",")),
                    library.cset("coli", library.add(library.cv("coli"), library.int_(1))),
                    tid(builder.use("out"), builder.field(builder.use("col"), "sql_name")),
                ),
                ts(builder.use("out"), ")"),
                ts(builder.use("out"), "as"),
                ts(builder.use("out"), "("),
                library.if_(
                    builder.field(w, "recursive"),
                    builder.let("real_errs", library.g(c, "errs")),
                    library.m(c, "set_errs", library.call("errs_new")),
                    builder.let(
                        "first",
                        library.call(
                            "query_body_build",
                            builder.tuple(
                                library.g(builder.use("cte"), "body"),
                                c,
                                builder.use("cpath"),
                                library.variant("res_count", "many"),
                            ),
                        ),
                    ),
                    library.m(c, "set_errs", builder.use("real_errs")),
                    builder.let("rfields", library.new_list("field_info")),
                    library.range_(
                        library.len_(builder.use("cols")),
                        "k",
                        builder.let("col", library.get(builder.use("cols"), builder.use("k"))),
                        builder.match_of(
                            builder.field(builder.use("col"), "type"),
                            "want",
                            None,
                            (
                                "some",
                                library.push(
                                    builder.use("rfields"),
                                    library.mk(
                                        "field_info",
                                        entry("field_id", builder.field(builder.use("col"), "field_id")),
                                        entry("sql_name", builder.field(builder.use("col"), "sql_name")),
                                        entry("type", builder.use("want")),
                                    ),
                                ),
                            ),
                            (
                                "none",
                                library.if_(
                                    library.lt(
                                        builder.use("k"), library.len_(builder.field(builder.use("first"), "type"))
                                    ),
                                    library.push(
                                        builder.use("rfields"),
                                        library.mk(
                                            "field_info",
                                            entry("field_id", builder.field(builder.use("col"), "field_id")),
                                            entry("sql_name", builder.field(builder.use("col"), "sql_name")),
                                            entry(
                                                "type",
                                                builder.field(
                                                    library.get(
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
                        library.g(c, "tables"),
                        "put",
                        builder.tuple(
                            builder.use("ctid"),
                            library.new(
                                "table_info",
                                entry("sql_name", builder.use("ctid")),
                                entry("fields", builder.use("rfields")),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "bb",
                    library.call(
                        "query_body_build",
                        builder.tuple(
                            library.g(builder.use("cte"), "body"),
                            c,
                            builder.use("cpath"),
                            library.variant("res_count", "many"),
                        ),
                    ),
                ),
                library.if_(
                    library.not_(
                        library.eq(
                            library.len_(builder.field(builder.use("bb"), "type")), library.len_(builder.use("cols"))
                        )
                    ),
                    context_error(
                        library,
                        c,
                        builder.use("cpath"),
                        "Select returns ",
                        library.to_s(library.len_(builder.field(builder.use("bb"), "type"))),
                        " columns but the CTE needs exactly ",
                        library.to_s(library.len_(builder.use("cols"))),
                        " columns",
                    ),
                ),
                builder.let("fields", library.new_list("field_info")),
                library.range_(
                    library.len_(builder.use("cols")),
                    "k",
                    builder.let("col", library.get(builder.use("cols"), builder.use("k"))),
                    builder.let(
                        "has_got", library.lt(builder.use("k"), library.len_(builder.field(builder.use("bb"), "type")))
                    ),
                    builder.let(
                        "ctype",
                        library.match(
                            builder.field(builder.use("col"), "type"),
                            "want",
                            [
                                (
                                    "some",
                                    library.block_value(
                                        library.if_(
                                            builder.use("has_got"),
                                            library.call(
                                                "check_assignable",
                                                builder.tuple(
                                                    library.g(c, "errs"),
                                                    pp(
                                                        builder.use("cpath"),
                                                        "Select return ",
                                                        library.to_s(builder.use("k")),
                                                    ),
                                                    builder.use("want"),
                                                    library.one_binding_type(
                                                        builder.field(
                                                            library.get(
                                                                builder.field(builder.use("bb"), "type"),
                                                                builder.use("k"),
                                                            ),
                                                            "type",
                                                        )
                                                    ),
                                                    library.none("expr"),
                                                ),
                                            ),
                                        ),
                                        library.some("type", builder.use("want")),
                                    ),
                                ),
                                (
                                    "none",
                                    library.cond(
                                        builder.use("has_got"),
                                        library.some(
                                            "type",
                                            builder.field(
                                                library.get(builder.field(builder.use("bb"), "type"), builder.use("k")),
                                                "type",
                                            ),
                                        ),
                                        library.none("type"),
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
                            library.push(
                                builder.use("fields"),
                                library.mk(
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
                    library.g(c, "tables"),
                    "put",
                    builder.tuple(
                        builder.use("ctid"),
                        library.new(
                            "table_info", entry("sql_name", builder.use("ctid")), entry("fields", builder.use("fields"))
                        ),
                    ),
                ),
                ts(builder.use("out"), builder.field(builder.use("bb"), "sql")),
                ts(builder.use("out"), ")"),
            ),
            library.ret(text(builder.use("out"))),
        ]

    library.func("with_build", ("tup", "qctx", ("list", "str"), "with"), "str", with_build)

    def junction_build():
        c, pth, base, js = library.a(0), library.a(1), library.a(2), library.a(3)
        return [
            builder.let("out", tok()),
            library.cell("ji", library.int_(0)),
            library.each(
                js,
                "j",
                builder.let("jpath", pp(pth, "Junction ", library.to_s(library.cv("ji")))),
                library.cset("ji", library.add(library.cv("ji"), library.int_(1))),
                ts(builder.use("out"), junction_sql(builder.field(builder.use("j"), "op"))),
                builder.let(
                    "jb",
                    library.call(
                        "query_body_build",
                        builder.tuple(
                            builder.field(builder.use("j"), "body"),
                            c,
                            builder.use("jpath"),
                            library.variant("res_count", "many"),
                        ),
                    ),
                ),
                library.drop(
                    library.call(
                        "check_general_same",
                        builder.tuple(c, builder.use("jpath"), base, builder.field(builder.use("jb"), "type")),
                    )
                ),
                ts(builder.use("out"), builder.field(builder.use("jb"), "sql")),
            ),
            library.ret(text(builder.use("out"))),
        ]

    library.func(
        "junction_build", ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "junction")), "str", junction_build
    )

    # ---- select.rs

    # The crate's per-join-type scope update (`select.rs`/`select_body.rs` `match je.type_`).
    def join_scope_add():
        scope, jt, nfs = library.a(0), library.a(1), library.a(2)

        def put(x):
            return library.call(
                "scope_put", builder.tuple(scope, builder.field(x, "binding"), builder.field(x, "type"))
            )

        return [
            library.match(
                jt,
                "_",
                [
                    ("inner", library.each(nfs, "nf", put(builder.use("nf")))),
                    ("cross", library.each(nfs, "nf", put(builder.use("nf")))),
                    ("left", library.each(nfs, "nf", put(join_opt_bt(builder.use("nf"))))),
                    (
                        "right",
                        builder.sequence(
                            library.call("scope_opt_all", scope), library.each(nfs, "nf", put(builder.use("nf")))
                        ),
                    ),
                    (
                        "full",
                        builder.sequence(
                            library.call("scope_opt_all", scope),
                            library.each(nfs, "nf", put(join_opt_bt(builder.use("nf")))),
                        ),
                    ),
                ],
            )
        ]

    library.func("join_scope_add", ("tup", "scope", "join_type", ("list", "bt")), None, join_scope_add)

    def join_sql(t):
        return library.match(t, "_", [(k, library.s(v)) for k, v in JOIN_SQL.items()])

    # The output columns of a table function source (`select.rs` `JoinSource::Func`, the `'fields` block):
    # `((ctx, path, func, alias, arg types))`.
    def func_source_fields():
        c, pth, fs, alias, ats = [library.a(i) for i in range(5)]
        name = builder.field(fs, "name")

        def apath(i):
            return pp(pth, "Arg ", library.to_s(i))

        def scalar(i, k):
            """`assert_scalar` of arg `i`'s type, `k(t)` the statements on success; returns no columns on failure."""
            return builder.match_of(
                library.call("assert_scalar", builder.tuple(library.g(c, "errs"), apath(i), library.get(ats, i))),
                "t",
                None,
                ("none", library.ret(library.new_list("bt"))),
                ("some", builder.sequence(*k(builder.use("t")))),
            )

        return [
            builder.let("types", library.new_list("type")),
            library.ifel(
                library.eq(name, library.s("unnest")),
                [
                    library.range_(
                        library.len_(ats),
                        "ai",
                        scalar(
                            builder.use("ai"),
                            lambda t: [
                                library.if_(
                                    library.not_(builder.field(t, "arr")),
                                    context_error(
                                        library,
                                        c,
                                        apath(builder.use("ai")),
                                        "`unnest` arguments must be arrays, but got ",
                                        library.call("type_debug", t),
                                    ),
                                    library.ret(library.new_list("bt")),
                                ),
                                library.push(builder.use("types"), library.with_flag(t, "arr", library.false())),
                            ],
                        ),
                    )
                ],
                [
                    library.ifel(
                        library.eq(name, library.s("generate_series")),
                        [
                            library.if_(
                                library.eq(library.len_(ats), library.int_(0)),
                                context_error(library, c, pth, "`generate_series` needs a start argument"),
                                library.ret(library.new_list("bt")),
                            ),
                            scalar(
                                library.int_(0),
                                lambda t: [
                                    library.push(
                                        builder.use("types"),
                                        library.mk(
                                            "type",
                                            entry("arr", library.false()),
                                            entry("opt", library.false()),
                                            entry("type", builder.field(t, "type")),
                                        ),
                                    )
                                ],
                            ),
                        ],
                        [
                            context_error(
                                library,
                                c,
                                pth,
                                "Unsupported table function ",
                                name,
                                ", its output columns aren't known (supported: unnest, generate_series)",
                            ),
                            library.ret(library.new_list("bt")),
                        ],
                    )
                ],
            ),
            builder.let("names", library.new_list("str")),
            library.ifel(
                library.eq(library.len_(builder.use("types")), library.int_(1)),
                [
                    library.push(
                        builder.use("names"), library.match(alias, "al", [("some", builder.use("al")), ("none", name)])
                    )
                ],
                [library.range_(library.len_(builder.use("types")), "ni", library.push(builder.use("names"), name))],
            ),
            library.if_(
                builder.field(fs, "with_ordinality"),
                library.push(builder.use("types"), library.make_type("i64")),
                library.push(builder.use("names"), library.s("ordinality")),
            ),
            builder.let("cols", builder.field(fs, "columns")),
            library.if_(
                library.lt(library.int_(0), library.len_(builder.use("cols"))),
                library.if_(
                    library.not_(library.is_some(alias)),
                    context_error(library, c, pth, "Column aliases on a table function need a table alias"),
                ),
                library.if_(
                    library.lt(library.len_(builder.use("names")), library.len_(builder.use("cols"))),
                    context_error(
                        library,
                        c,
                        pth,
                        "Table function ",
                        name,
                        " has ",
                        library.to_s(library.len_(builder.use("names"))),
                        " columns but ",
                        library.to_s(library.len_(builder.use("cols"))),
                        " aliases were given",
                    ),
                ),
                library.range_(
                    library.len_(builder.use("cols")),
                    "ci",
                    library.if_(
                        library.lt(builder.use("ci"), library.len_(builder.use("names"))),
                        library.list_set(
                            builder.use("names"), builder.use("ci"), library.get(builder.use("cols"), builder.use("ci"))
                        ),
                    ),
                ),
            ),
            builder.let("seen", library.new_list("str")),
            library.each(
                builder.use("names"),
                "n",
                library.ifel(
                    contains(library, builder.use("seen"), lambda x: x, builder.use("n")),
                    [
                        context_error(
                            library,
                            c,
                            pth,
                            "Table function ",
                            name,
                            " has multiple columns named ",
                            library.call("str_debug", builder.use("n")),
                            ", give them column aliases",
                        )
                    ],
                    [library.push(builder.use("seen"), builder.use("n"))],
                ),
            ),
            builder.let("out", library.new_list("bt")),
            library.range_(
                library.len_(builder.use("names")),
                "k",
                library.push(
                    builder.use("out"),
                    library.mk(
                        "bt",
                        entry(
                            "binding",
                            library.mk(
                                "binding",
                                entry("id", library.get(builder.use("names"), builder.use("k"))),
                                entry("table_id", name),
                            ),
                        ),
                        entry("type", library.get(builder.use("types"), builder.use("k"))),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ]

    library.func(
        "func_source_fields",
        ("tup", "qctx", ("list", "str"), "func_source", ("opt", "str"), ("list", ("list", "bt"))),
        ("list", "bt"),
        func_source_fields,
    )

    def named_source_build():
        c, pth, src = library.a(0), library.a(1), library.a(2)

        def subsel(lateral):
            return library.block_value(
                builder.let(
                    "sb",
                    library.call(
                        "select_build",
                        builder.tuple(
                            builder.use("js"), c, pp(pth, "From subselect"), library.variant("res_count", "many")
                        ),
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
            builder.let(
                "tkey", library.match(builder.field(src, "source"), "tk", [("table", builder.use("tk"))], library.s(""))
            ),
            builder.let(
                "fields",
                library.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        ("subsel", subsel(False)),
                        ("lateral", subsel(True)),
                        (
                            "table",
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, c, builder.use("js"))),
                                    context_error(
                                        library,
                                        c,
                                        pp(pth, "From"),
                                        "No table with id ",
                                        table_ref_debug(library, builder.use("js")),
                                        " in version",
                                    ),
                                    library.ret(library.empty_built()),
                                ),
                                builder.let("info", lookup_table(library, c, builder.use("js"))),
                                tid(builder.use("out"), library.g(builder.use("info"), "sql_name")),
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                tid(builder.use("out"), builder.field(builder.use("js"), "name")),
                                ts(builder.use("out"), "("),
                                builder.let("arg_types", library.new_list(("list", "bt"))),
                                library.cell("fai", library.int_(0)),
                                library.each(
                                    builder.field(builder.use("js"), "args"),
                                    "fa",
                                    library.if_(
                                        library.lt(library.int_(0), library.cv("fai")), ts(builder.use("out"), ",")
                                    ),
                                    builder.let(
                                        "fab",
                                        library.build(
                                            c,
                                            pp(pth, "Arg ", library.to_s(library.cv("fai"))),
                                            library.call("scope_new"),
                                            builder.use("fa"),
                                        ),
                                    ),
                                    library.cset("fai", library.add(library.cv("fai"), library.int_(1))),
                                    library.push(builder.use("arg_types"), builder.field(builder.use("fab"), "type")),
                                    ts(builder.use("out"), builder.field(builder.use("fab"), "sql")),
                                ),
                                ts(builder.use("out"), ")"),
                                library.if_(
                                    builder.field(builder.use("js"), "with_ordinality"),
                                    ts(builder.use("out"), "with ordinality"),
                                ),
                                library.call(
                                    "func_source_fields",
                                    builder.tuple(
                                        c, pth, builder.use("js"), builder.field(src, "alias"), builder.use("arg_types")
                                    ),
                                ),
                            ),
                        ),
                        ("empty", library.new_list("bt")),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(src, "alias"),
                "al",
                None,
                ("none", library.ret(built(builder.use("fields"), text(builder.use("out"))))),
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
                                library.if_(
                                    library.lt(
                                        library.int_(0), library.len_(builder.field(builder.use("fsrc"), "columns"))
                                    ),
                                    ts(builder.use("out"), "("),
                                    library.cell("aci", library.int_(0)),
                                    library.each(
                                        builder.field(builder.use("fsrc"), "columns"),
                                        "ac",
                                        library.if_(
                                            library.lt(library.int_(0), library.cv("aci")), ts(builder.use("out"), ",")
                                        ),
                                        library.cset("aci", library.add(library.cv("aci"), library.int_(1))),
                                        tid(builder.use("out"), builder.use("ac")),
                                    ),
                                    ts(builder.use("out"), ")"),
                                ),
                            ),
                            (
                                "table",
                                builder.call_method(
                                    library.g(c, "table_aliases"),
                                    "put",
                                    builder.tuple(builder.use("al"), builder.use("fsrc")),
                                ),
                            ),
                        ),
                        builder.let("aliased", library.new_list("bt")),
                        library.each(
                            builder.use("fields"),
                            "af",
                            library.push(
                                builder.use("aliased"),
                                library.mk(
                                    "bt",
                                    entry(
                                        "binding",
                                        library.mk(
                                            "binding",
                                            entry("id", builder.field(builder.use("af"), "binding", "id")),
                                            entry("table_id", builder.use("al")),
                                        ),
                                    ),
                                    entry("type", builder.field(builder.use("af"), "type")),
                                ),
                            ),
                        ),
                        library.ret(built(builder.use("aliased"), text(builder.use("out")))),
                    ),
                ),
            ),
        ]

    library.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def checked_bool_clause(out, c, pth, clause, seg, x, scope):
        return query_common.checked_boolean_clause(library, ("cx", "cpath", "cb"), out, c, pth, clause, seg, x, scope)

    def where_clause(out, c, pth, where, scope):
        return checked_bool_clause(out, c, pth, "where", "Where", where, scope)

    def group_clause(out, c, pth, group, scope):
        return library.if_(
            library.lt(library.int_(0), library.len_(group)),
            ts(out, "group by"),
            library.cell("gi", library.int_(0)),
            library.each(
                group,
                "gx",
                builder.let("gpath", pp(pth, "Group by clause ", library.to_s(library.cv("gi")))),
                library.if_(library.lt(library.int_(0), library.cv("gi")), ts(out, ",")),
                library.cset("gi", library.add(library.cv("gi"), library.int_(1))),
                builder.let("gb", library.build(c, builder.use("gpath"), scope, builder.use("gx"))),
                ts(out, builder.field(builder.use("gb"), "sql")),
            ),
        )

    def source_and_joins(c, pth, src, joins, lateral):
        """Builds the source and the joins into `src` (built), `scope` and `join_sqls`; `lateral` pushes the scope so
        far as an outer scope while building a lateral or function join source (select only)."""
        return [
            builder.let("src", library.call("named_source_build", builder.tuple(c, pth, src))),
            library.each(
                builder.field(builder.use("src"), "type"),
                "sf",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("sf"), "binding"),
                        builder.field(builder.use("sf"), "type"),
                    ),
                ),
            ),
            builder.let("join_sqls", library.new_list("str")),
            library.cell("ji", library.int_(0)),
            library.each(
                joins,
                "j",
                builder.let("jpath", pp(pth, "Join ", library.to_s(library.cv("ji")))),
                library.cset("ji", library.add(library.cv("ji"), library.int_(1))),
                builder.let("jo", tok()),
                ts(builder.use("jo"), join_sql(builder.field(builder.use("j"), "type"))),
                ts(builder.use("jo"), "join"),
                *(
                    [
                        builder.let(
                            "lateral",
                            library.is_tag(builder.field(builder.use("j"), "source", "source"), ["lateral", "func"]),
                        ),
                        library.if_(
                            builder.use("lateral"),
                            library.m(c, "push_outer", library.call("scope_clone", builder.use("scope"))),
                        ),
                    ]
                    if lateral
                    else []
                ),
                builder.let(
                    "jb",
                    library.call(
                        "named_source_build",
                        builder.tuple(c, builder.use("jpath"), builder.field(builder.use("j"), "source")),
                    ),
                ),
                *([library.if_(builder.use("lateral"), library.m(c, "pop_outer", builder.tuple()))] if lateral else []),
                ts(builder.use("jo"), builder.field(builder.use("jb"), "sql")),
                library.call(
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
                                        library.build(
                                            c, pp(builder.use("jpath"), "On"), builder.use("scope"), builder.use("on")
                                        ),
                                    ),
                                    library.call(
                                        "check_bool",
                                        builder.tuple(
                                            c, builder.use("jpath"), builder.field(builder.use("onb"), "type")
                                        ),
                                    ),
                                ]
                                if lateral
                                else [
                                    builder.let(
                                        "onb",
                                        library.build(c, builder.use("jpath"), builder.use("scope"), builder.use("on")),
                                    )
                                ]
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("jo"))),
            ),
        ]

    # `check_count_type((ctx, path, clause, type))` (select.rs)
    library.func(
        "check_count_type",
        ("tup", "qctx", ("list", "str"), "str", ("list", "bt")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar", builder.tuple(library.g(library.a(0), "errs"), library.a(1), library.a(3))
                ),
                "lt",
                builder.sequence(),
                (
                    "some",
                    library.if_(
                        library.or_(
                            library.not_(
                                library.is_tag(
                                    builder.field(builder.use("lt"), "type", "type"),
                                    ["any_int", "i16", "i32", "i64", "u32"],
                                )
                            ),
                            builder.field(builder.use("lt"), "opt"),
                        ),
                        context_error(
                            library,
                            library.a(0),
                            library.a(1),
                            library.a(2),
                            " must be a non-optional integer, but the expression has type ",
                            library.call("type_debug", builder.use("lt")),
                        ),
                    ),
                ),
            )
        ],
    )

    def select_build():
        q, c, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3)

        def g(f):
            return library.g(q, "get_" + f)

        return [
            builder.let("out", tok()),
            builder.match_of(
                g("with"),
                "w",
                builder.sequence(),
                ("some", ts(builder.use("out"), library.call("with_build", builder.tuple(c, pth, builder.use("w"))))),
            ),
            builder.let("scope", library.call("scope_new")),
            *source_and_joins(c, pth, g("table"), g("join"), True),
            ts(builder.use("out"), "select"),
            library.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            library.if_(
                library.lt(library.int_(0), library.len_(g("distinct_on"))),
                ts(builder.use("out"), "distinct on ("),
                library.cell("di", library.int_(0)),
                library.each(
                    g("distinct_on"),
                    "dx",
                    library.if_(library.lt(library.int_(0), library.cv("di")), ts(builder.use("out"), ",")),
                    builder.let(
                        "db",
                        library.build(
                            c,
                            pp(pth, "Distinct on ", library.to_s(library.cv("di"))),
                            builder.use("scope"),
                            builder.use("dx"),
                        ),
                    ),
                    library.cset("di", library.add(library.cv("di"), library.int_(1))),
                    ts(builder.use("out"), builder.field(builder.use("db"), "sql")),
                ),
                ts(builder.use("out"), ")"),
            ),
            library.if_(
                library.eq(library.len_(g("returning")), library.int_(0)),
                context_error(library, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_values_build",
                    builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc),
                ),
            ),
            library.if_(
                library.not_(library.is_tag(builder.field(g("table"), "source"), ["empty"])),
                ts(builder.use("out"), "from"),
                ts(builder.use("out"), builder.field(builder.use("src"), "sql")),
                library.each(builder.use("join_sqls"), "js", ts(builder.use("out"), builder.use("js"))),
            ),
            where_clause(builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            group_clause(builder.use("out"), c, pth, g("group"), builder.use("scope")),
            checked_bool_clause(builder.use("out"), c, pth, "having", "Having", g("having"), builder.use("scope")),
            library.if_(
                library.lt(library.int_(0), library.len_(g("junctions"))),
                ts(
                    builder.use("out"),
                    library.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junctions"))),
                ),
            ),
            builder.let("order_scope", library.call("scope_clone", builder.use("scope"))),
            library.each(
                builder.use("out_type"),
                "ot",
                library.if_(
                    library.not_(library.eq(builder.field(builder.use("ot"), "binding", "id"), library.s(""))),
                    library.call(
                        "scope_put",
                        builder.tuple(
                            builder.use("order_scope"),
                            library.mk(
                                "binding",
                                entry("id", builder.field(builder.use("ot"), "binding", "id")),
                                entry("table_id", library.s("")),
                            ),
                            builder.field(builder.use("ot"), "type"),
                        ),
                    ),
                ),
            ),
            order_clause(
                library, builder.use("out"), c, pth, g("order"), builder.use("order_scope"), "Order by clause "
            ),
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
                                "lb", library.build(c, builder.use("lpath"), builder.use("scope"), builder.use("lo"))
                            ),
                            library.call(
                                "check_count_type",
                                builder.tuple(
                                    c, builder.use("lpath"), library.s(clause), builder.field(builder.use("lb"), "type")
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
                        library.if_(
                            library.is_some(g("limit")),
                            context_error(library, c, pth, "A select can't have both `limit` and `fetch`"),
                        ),
                        library.if_(
                            library.and_(
                                builder.field(builder.use("fe"), "with_ties"),
                                library.eq(library.len_(g("order")), library.int_(0)),
                            ),
                            context_error(library, c, pth, "`fetch ... with ties` requires `order by`"),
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
                                        "fb",
                                        library.build(c, builder.use("fpath"), builder.use("scope"), builder.use("fq")),
                                    ),
                                    library.call(
                                        "check_count_type",
                                        builder.tuple(
                                            c,
                                            builder.use("fpath"),
                                            library.s("fetch"),
                                            builder.field(builder.use("fb"), "type"),
                                        ),
                                    ),
                                    ts(builder.use("out"), builder.field(builder.use("fb"), "sql")),
                                ),
                            ),
                        ),
                        ts(
                            builder.use("out"),
                            library.cond(
                                builder.field(builder.use("fe"), "with_ties"),
                                library.s("rows with ties"),
                                library.s("rows only"),
                            ),
                        ),
                    ),
                ),
            ),
            library.if_(
                library.and_(
                    library.lt(library.int_(0), library.len_(g("lock"))),
                    library.or_(
                        g("distinct"),
                        library.lt(library.int_(0), library.len_(g("distinct_on"))),
                        library.lt(library.int_(0), library.len_(g("group"))),
                        library.is_some(g("having")),
                        library.lt(library.int_(0), library.len_(g("junctions"))),
                    ),
                ),
                context_error(
                    library, c, pth, "Row locks can't be used with `distinct`, `group by`, `having`, or set operations"
                ),
            ),
            builder.let("lock_sources", library.new_list("named_source", g("table"))),
            library.each(
                g("join"), "lj", library.push(builder.use("lock_sources"), builder.field(builder.use("lj"), "source"))
            ),
            library.cell("lki", library.int_(0)),
            library.each(
                g("lock"),
                "lk",
                builder.let("lpath", pp(pth, "Lock ", library.to_s(library.cv("lki")))),
                library.cset("lki", library.add(library.cv("lki"), library.int_(1))),
                ts(
                    builder.use("out"),
                    library.match(
                        builder.field(builder.use("lk"), "strength"),
                        "_",
                        [(t, library.s(s)) for t, s in LOCK_STRENGTHS],
                    ),
                ),
                library.if_(
                    library.lt(library.int_(0), library.len_(builder.field(builder.use("lk"), "of"))),
                    ts(builder.use("out"), "of"),
                    library.cell("ofi", library.int_(0)),
                    library.each(
                        builder.field(builder.use("lk"), "of"),
                        "ofn",
                        library.if_(library.lt(library.int_(0), library.cv("ofi")), ts(builder.use("out"), ",")),
                        library.cset("ofi", library.add(library.cv("ofi"), library.int_(1))),
                        builder.match_of(
                            library.call(
                                "lock_source_sql_name",
                                builder.tuple(c, builder.use("lock_sources"), builder.use("ofn")),
                            ),
                            "lsn",
                            None,
                            ("some", tid(builder.use("out"), builder.use("lsn"))),
                            (
                                "none",
                                context_error(
                                    library,
                                    c,
                                    builder.use("lpath"),
                                    "Locked table ",
                                    library.call("str_debug", builder.use("ofn")),
                                    " isn't a source in this select",
                                ),
                            ),
                        ),
                    ),
                ),
                library.match(
                    builder.field(builder.use("lk"), "wait"),
                    "_",
                    [
                        ("nowait", ts(builder.use("out"), "nowait")),
                        ("skip_locked", ts(builder.use("out"), "skip locked")),
                    ],
                    builder.sequence(),
                ),
            ),
            library.ret(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    # The SQL name a `for ... of NAME` lock refers to: the first source aliased NAME (its alias), or the first
    # unaliased table source with id NAME (its SQL name, if the table is known).
    library.func(
        "lock_source_sql_name",
        ("tup", "qctx", ("list", "named_source"), "str"),
        ("opt", "str"),
        lambda: [
            library.each(
                library.a(1),
                "ls",
                builder.match_of(
                    builder.field(builder.use("ls"), "alias"),
                    "la",
                    None,
                    (
                        "some",
                        library.if_(
                            library.eq(builder.use("la"), library.a(2)),
                            library.ret(library.some("str", builder.use("la"))),
                        ),
                    ),
                    (
                        "none",
                        builder.match_of(
                            builder.field(builder.use("ls"), "source"),
                            "lt",
                            builder.sequence(),
                            (
                                "table",
                                library.if_(
                                    library.eq(builder.use("lt"), library.a(2)),
                                    library.ret(
                                        library.cond(
                                            has_table(library, library.a(0), builder.use("lt")),
                                            library.some(
                                                "str",
                                                library.g(
                                                    lookup_table(library, library.a(0), builder.use("lt")), "sql_name"
                                                ),
                                            ),
                                            library.none("str"),
                                        )
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(library.none("str")),
        ],
    )

    library.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)

    # ---- select_body.rs

    def select_body_build_internal():
        q, c, inject, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3), library.a(4)

        def g(f):
            return library.g(q, "get_" + f)

        return [
            builder.let("scope", library.call("scope_clone", inject)),
            *source_and_joins(c, pth, g("table"), g("join"), False),
            builder.let("out", tok()),
            ts(builder.use("out"), "select"),
            library.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            library.if_(
                library.eq(library.len_(g("returning")), library.int_(0)),
                context_error(library, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_values_build",
                    builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc),
                ),
            ),
            ts(builder.use("out"), "from"),
            ts(builder.use("out"), builder.field(builder.use("src"), "sql")),
            library.each(builder.use("join_sqls"), "js", ts(builder.use("out"), builder.use("js"))),
            where_clause(builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            group_clause(builder.use("out"), c, pth, g("group"), builder.use("scope")),
            checked_bool_clause(builder.use("out"), c, pth, "having", "Having", g("having"), builder.use("scope")),
            order_clause(library, builder.use("out"), c, pth, g("order"), builder.use("scope"), "Order by clause "),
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
                                "lb", library.build(c, builder.use("lpath"), builder.use("scope"), builder.use("lo"))
                            ),
                            library.drop(
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        c,
                                        builder.use("lpath"),
                                        builder.field(builder.use("lb"), "type"),
                                        library.one_binding_type(library.make_type("i64")),
                                    ),
                                )
                            ),
                            ts(builder.use("out"), builder.field(builder.use("lb"), "sql")),
                        ),
                    ),
                )
                for clause, label in [("limit", "Limit"), ("offset", "Offset")]
            ],
            library.if_(
                library.lt(library.int_(0), library.len_(g("junctions"))),
                ts(
                    builder.use("out"),
                    library.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junctions"))),
                ),
            ),
            library.ret(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    library.func(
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
                library.match(
                    builder.use("oc"),
                    "ocv",
                    [
                        ("do_nothing", library.new_list("field_ref")),
                        ("do_nothing_on", builder.use("ocv")),
                        ("do_update", builder.field(builder.use("ocv"), "conflict")),
                    ],
                ),
            ),
            builder.let(
                "set",
                library.match(
                    builder.use("oc"),
                    "ocv",
                    [("do_update", library.some(("list", "set_pair"), builder.field(builder.use("ocv"), "set")))],
                    library.none(("list", "set_pair")),
                ),
            ),
            *conflict_target(library, c, pth, g, tfield),
            builder.match_of(
                builder.use("set"),
                "st",
                None,
                (
                    "some",
                    builder.sequence(
                        library.if_(
                            library.eq(library.len_(builder.use("cf")), library.int_(0)),
                            context_error(
                                library,
                                c,
                                pth,
                                "PostgreSQL requires a conflict target (list of fields) for `on conflict do update`",
                            ),
                        ),
                        *conflict_update(library, c, pth, g, info),
                    ),
                ),
                ("none", ts(builder.use("out"), "do nothing")),
            ),
        ]

    library.func(
        "insert_build",
        ("tup", "insert", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(library, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    library.func(
        "update_build",
        ("tup", "update", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(library, lambda q: [], where_clause),
    )

    library.func(
        "delete_build",
        ("tup", "delete", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            library, lambda q: [], lambda c, pth: extra_sql_list(library, "using", "ui"), where_clause
        ),
    )

    library.func(
        "query_body_build",
        ("tup", "query_body", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "qb",
                    [
                        (
                            "select",
                            library.call(
                                "select_build",
                                builder.tuple(builder.use("qb"), library.a(1), library.a(2), library.a(3)),
                            ),
                        ),
                        (
                            "select_body",
                            library.call(
                                "select_body_build_internal",
                                builder.tuple(
                                    builder.use("qb"),
                                    library.a(1),
                                    library.call("scope_new"),
                                    library.a(2),
                                    library.a(3),
                                ),
                            ),
                        ),
                        (
                            "insert",
                            library.call(
                                "insert_build",
                                builder.tuple(builder.use("qb"), library.a(1), library.a(2), library.a(3)),
                            ),
                        ),
                        (
                            "update",
                            library.call(
                                "update_build",
                                builder.tuple(builder.use("qb"), library.a(1), library.a(2), library.a(3)),
                            ),
                        ),
                        (
                            "delete",
                            library.call(
                                "delete_build",
                                builder.tuple(builder.use("qb"), library.a(1), library.a(2), library.a(3)),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    # ---- builders (mod.rs)

    for obj in ["select", "select_body"]:
        add_returns(library, obj)
        setter(library, obj, "where_", "where_", "expr", lambda x: library.some("expr", x))
        setter(library, obj, "group", "group", ("list", "expr"))
        setter(library, obj, "limit", "limit", "expr", lambda x: library.some("expr", x))
        setter(library, obj, "offset", "offset", "expr", lambda x: library.some("expr", x))
        setter(library, obj, "distinct", "distinct", "bool")
        library.method(
            obj,
            "order",
            ("tup", "expr", "order"),
            None,
            lambda: [
                library.push(
                    library.inner("order"),
                    library.mk("order_by", entry("expr", library.a(0)), entry("order", library.a(1))),
                )
            ],
        )
        library.method(
            obj,
            "orders",
            ("list", ("tup", "expr", "order")),
            None,
            lambda: [
                library.each(
                    library.call("order_bys", builder.use("arg")),
                    "o",
                    library.push(library.inner("order"), builder.use("o")),
                )
            ],
        )
        pusher(library, obj, "join", "join", "join")
        pusher(library, obj, "junction", "junctions", "junction")
        setter(library, obj, "having", "having", "expr", lambda x: library.some("expr", x))
    setter(library, "select", "with", "with", "with", lambda x: library.some("with", x))
    setter(library, "select", "distinct_on", "distinct_on", ("list", "expr"))
    setter(library, "select", "fetch", "fetch", "select_fetch", lambda x: library.some("select_fetch", x))
    pusher(library, "select", "lock", "lock", "select_lock")
    for obj in ["insert", "update", "delete"]:
        add_returns(library, obj)
    setter(
        library, "insert", "on_conflict", "on_conflict", "insert_conflict", lambda x: library.some("insert_conflict", x)
    )
    library.method(
        "insert",
        "on_conflict_do_nothing",
        "()",
        None,
        lambda: [
            module_builder.set(
                library.inner("on_conflict"),
                library.some("insert_conflict", library.variant("insert_conflict", "do_nothing")),
            )
        ],
    )

    library.method(
        "insert",
        "on_conflict_do_update",
        ("tup", ("list", "field"), ("list", ("tup", "field", "expr"))),
        None,
        lambda: [
            module_builder.set(
                library.inner("on_conflict"),
                library.some(
                    "insert_conflict",
                    library.variant(
                        "insert_conflict",
                        "do_update",
                        library.mk(
                            "do_update",
                            entry("conflict", field_refs(library, library.a(0))),
                            entry("set", set_pairs(library, library.a(1))),
                        ),
                    ),
                ),
            )
        ],
    )
    setter(library, "insert", "source", "source", "insert_source")
    for obj in ["update", "delete"]:
        setter(library, obj, "where_", "where_", "expr", lambda x: library.some("expr", x))
        setter(library, obj, "alias", "alias", "str", lambda x: library.some("str", x))
    pusher(library, "update", "from", "from", "named_source")
    pusher(library, "delete", "using", "using", "named_source")
    setter(library, "delete", "with", "with", "with", lambda x: library.some("with", x))

    def table_source(t):
        """`pg/mod.rs` `new_select`/`new_select_body`: the table aliased by its own id."""
        return library.mk(
            "named_source",
            entry("alias", library.some("str", library.g(t, "id"))),
            entry("source", library.variant("join_source", "table", library.g(t, "id"))),
        )

    def new_select(src):
        return new_defaulted(library, "select", src, SELECT_FIELDS)

    def new_select_body(src):
        return new_defaulted(library, "select_body", src, SELECT_BODY_FIELDS)

    library.func("new_select", "table", "select", lambda: [library.ret(new_select(table_source(builder.use("arg"))))])
    library.func("new_select_from", "named_source", "select", lambda: [library.ret(new_select(builder.use("arg")))])
    library.func(
        "new_select_body",
        "table",
        "select_body",
        lambda: [library.ret(new_select_body(table_source(builder.use("arg"))))],
    )
    library.func(
        "new_select_body_from",
        "named_source",
        "select_body",
        lambda: [library.ret(new_select_body(builder.use("arg")))],
    )

    library.func(
        "new_insert",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "insert",
        lambda: [
            *duplicate_check(library, "insert", "key"),
            library.ret(
                library.new(
                    "insert",
                    entry("on_conflict", library.none("insert_conflict")),
                    entry("returning", library.new_list("returning")),
                    entry("source", library.variant("insert_source", "values", set_pairs(library, library.a(1)))),
                    entry("table", library.g(library.a(0), "id")),
                )
            ),
        ],
    )
    library.func(
        "new_update",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "update",
        lambda: [
            *duplicate_check(library, "update", "key"),
            library.ret(
                library.new(
                    "update",
                    entry("alias", library.none("str")),
                    entry("from", library.new_list("named_source")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.g(library.a(0), "id")),
                    entry("values", set_pairs(library, library.a(1))),
                    entry("where_", library.none("expr")),
                )
            ),
        ],
    )
    library.func(
        "new_delete",
        "table",
        "delete",
        lambda: [
            library.ret(
                library.new(
                    "delete",
                    entry("alias", library.none("str")),
                    entry("using", library.new_list("named_source")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.g(builder.use("arg"), "id")),
                    entry("where_", library.none("expr")),
                    entry("with", library.none("with")),
                )
            )
        ],
    )
    for kind in QUERY_KINDS:
        library.func(
            "body_" + kind,
            kind,
            "query_body",
            lambda kind=kind: [library.ret(library.variant("query_body", kind, builder.use("arg")))],
        )
        if kind == "select_body":
            continue
        library.func(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [
                library.ret(
                    library.mk(
                        "query",
                        entry("name", library.a(1)),
                        entry("body", library.variant("query_body", kind, library.a(0))),
                        entry("res_count", library.a(2)),
                        entry("res_name", library.none("str")),
                    )
                )
            ],
        )
        library.func(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [
                library.ret(
                    library.mk(
                        "query",
                        entry("name", library.a(1)),
                        entry("body", library.variant("query_body", kind, library.a(0))),
                        entry("res_count", library.a(2)),
                        entry("res_name", library.some("str", library.a(3))),
                    )
                )
            ],
        )

    # named sources, joins, junctions, ctes
    library.func(
        "named_source",
        ("tup", "join_source", ("opt", "str")),
        "named_source",
        lambda: [library.ret(library.mk("named_source", entry("alias", library.a(1)), entry("source", library.a(0))))],
    )
    library.func(
        "join_source_empty", "()", "join_source", lambda: [library.ret(library.variant("join_source", "empty"))]
    )
    library.func(
        "join_source_table",
        "table",
        "join_source",
        lambda: [library.ret(library.variant("join_source", "table", library.g(builder.use("arg"), "id")))],
    )
    library.func(
        "join_source_table_id",
        "str",
        "join_source",
        lambda: [library.ret(library.variant("join_source", "table", builder.use("arg")))],
    )
    for kind in ["subsel", "lateral"]:
        library.func(
            "join_source_" + kind,
            "select",
            "join_source",
            lambda kind=kind: [library.ret(library.variant("join_source", kind, builder.use("arg")))],
        )
    library.func(
        "join_source_func",
        ("tup", "str", ("list", "expr"), "bool", ("list", "str")),
        "join_source",
        lambda: [
            library.ret(
                library.variant(
                    "join_source",
                    "func",
                    library.mk(
                        "func_source",
                        entry("name", library.a(0)),
                        entry("args", library.a(1)),
                        entry("with_ordinality", library.a(2)),
                        entry("columns", library.a(3)),
                    ),
                )
            )
        ],
    )
    library.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "expr")),
        "join",
        lambda: [
            library.ret(
                library.mk(
                    "join", entry("on", library.a(2)), entry("source", library.a(1)), entry("type", library.a(0))
                )
            )
        ],
    )
    library.func(
        "junction",
        ("tup", "junction_op", "query_body"),
        "junction",
        lambda: [library.ret(library.mk("junction", entry("body", library.a(1)), entry("op", library.a(0))))],
    )
    library.func(
        "cte_new",
        ("tup", "str", "query_body"),
        "cte",
        lambda: [
            library.ret(
                library.new(
                    "cte",
                    entry("body", library.a(1)),
                    entry("columns", library.new_list("cte_column")),
                    entry("table_id", library.a(0)),
                )
            )
        ],
    )
    library.method(
        "cte",
        "column",
        ("tup", "str", "type"),
        None,
        lambda: [
            library.push(
                library.inner("columns"),
                library.mk(
                    "cte_column",
                    entry("field_id", library.a(0)),
                    entry("sql_name", library.a(0)),
                    entry("type", library.some("type", library.a(1))),
                ),
            )
        ],
    )
    library.method(
        "cte",
        "column_inferred",
        "str",
        None,
        lambda: [
            library.push(
                library.inner("columns"),
                library.mk(
                    "cte_column",
                    entry("field_id", builder.use("arg")),
                    entry("sql_name", builder.use("arg")),
                    entry("type", library.none("type")),
                ),
            )
        ],
    )
    library.func(
        "with_new",
        ("tup", ("list", "cte"), "bool"),
        "with",
        lambda: [library.ret(library.mk("with", entry("ctes", library.a(0)), entry("recursive", library.a(1))))],
    )
    library.func(
        "insert_source_rows",
        ("tup", ("list", "field"), ("list", ("list", "expr"))),
        "insert_source",
        lambda: [
            library.ret(
                library.variant(
                    "insert_source",
                    "rows",
                    library.mk(
                        "insert_rows", entry("columns", field_refs(library, library.a(0))), entry("rows", library.a(1))
                    ),
                )
            )
        ],
    )
    library.func(
        "insert_source_select",
        ("tup", ("list", "field"), "select"),
        "insert_source",
        lambda: [
            library.ret(
                library.variant(
                    "insert_source",
                    "select",
                    library.mk(
                        "insert_select",
                        entry("columns", field_refs(library, library.a(0))),
                        entry("select", library.a(1)),
                    ),
                )
            )
        ],
    )
    library.func(
        "insert_conflict_do_nothing_on",
        ("list", "field"),
        "insert_conflict",
        lambda: [
            library.ret(library.variant("insert_conflict", "do_nothing_on", field_refs(library, builder.use("arg"))))
        ],
    )
    library.func(
        "returning",
        ("tup", "expr", ("opt", "str")),
        "returning",
        lambda: [library.ret(returning(library, library.a(0), library.a(1)))],
    )
    library.func(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [
            library.ret(library.mk("select_fetch", entry("quantity", library.a(0)), entry("with_ties", library.a(1))))
        ],
    )
    library.func(
        "select_lock",
        ("tup", "lock_strength", ("list", "str"), "lock_wait"),
        "select_lock",
        lambda: [
            library.ret(
                library.mk(
                    "select_lock",
                    entry("strength", library.a(0)),
                    entry("of", library.a(1)),
                    entry("wait", library.a(2)),
                )
            )
        ],
    )

    # ---- generate: queries against a version

    library.func(
        "version_tables_info",
        "version",
        ("map", "str", "table_info"),
        lambda: [
            builder.let("out", library.new_map("str", "table_info")),
            library.each(
                library.g(builder.use("arg"), "tables"),
                "t",
                builder.let("fis", library.new_list("field_info")),
                library.each(
                    library.g(builder.use("t"), "fields"),
                    "f",
                    library.push(
                        builder.use("fis"),
                        library.mk(
                            "field_info",
                            entry("field_id", library.g(builder.use("f"), "key")),
                            entry("sql_name", library.g(builder.use("f"), "id")),
                            entry("type", builder.field(library.g(builder.use("f"), "type"), "type")),
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("out"),
                    "put",
                    builder.tuple(
                        library.g(builder.use("t"), "id"),
                        library.new(
                            "table_info",
                            entry("sql_name", library.g(builder.use("t"), "id")),
                            entry("fields", builder.use("fis")),
                        ),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )

    library.func("build_query", ("tup", "version", "query"), "query_res", lambda: build_query(library))
    for kind in ["insert", "update", "delete"]:
        library.func(
            kind + "_build_migration",
            ("tup", kind, "version"),
            "str",
            lambda kind=kind: [
                builder.let(
                    "qc",
                    library.call(
                        "qctx_new",
                        builder.tuple(library.call("errs_new"), library.call("version_tables_info", library.a(1))),
                    ),
                ),
                library.ret(
                    builder.field(
                        library.call(
                            kind + "_build",
                            builder.tuple(
                                library.a(0),
                                builder.use("qc"),
                                library.new_list("str"),
                                library.variant("res_count", "none"),
                            ),
                        ),
                        "sql",
                    )
                ),
            ],
        )

    # ---- migration defaults (field.rs create)

    library.func(
        "migration_default_sql",
        ("tup", "migrate_ctx", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            builder.let("f", library.a(3)),
            builder.let("ftype", builder.field(library.g(builder.use("f"), "type"), "type")),
            builder.let("tables", library.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    library.a(2),
                    library.new(
                        "table_info",
                        entry("sql_name", library.a(2)),
                        entry(
                            "fields",
                            library.new_list(
                                "field_info",
                                library.mk(
                                    "field_info",
                                    entry("field_id", library.g(builder.use("f"), "id")),
                                    entry("sql_name", library.g(builder.use("f"), "id")),
                                    entry("type", builder.use("ftype")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "qc", library.call("qctx_new", builder.tuple(library.g(library.a(0), "errs"), builder.use("tables")))
            ),
            builder.let("res", library.build(builder.use("qc"), library.a(1), library.call("scope_new"), library.a(4))),
            library.call(
                "check_assignable",
                builder.tuple(
                    library.g(builder.use("qc"), "errs"),
                    library.a(1),
                    library.mk(
                        "type",
                        entry("arr", library.false()),
                        entry("opt", library.false()),
                        entry("type", builder.field(builder.use("ftype"), "type")),
                    ),
                    builder.field(builder.use("res"), "type"),
                    library.some("expr", library.a(4)),
                ),
            ),
            library.if_(
                library.lt(library.int_(0), library.len_(library.g(builder.use("qc"), "args"))),
                library.m(
                    library.g(builder.use("qc"), "errs"),
                    "err",
                    builder.tuple(
                        library.a(1),
                        library.cat(
                            "Default expressions must not have any parameters, but this has ",
                            library.to_s(library.len_(library.g(builder.use("qc"), "args"))),
                            " parameters",
                        ),
                    ),
                ),
            ),
            library.ret(builder.field(builder.use("res"), "sql")),
        ],
    )


def exports(library):
    from .pg_expr import BINARY_OPERATORS, JSON_KINDS, LITERALS, ORDERS, PREFIX_OPERATORS
    from .pg_schema import PRIMITIVES, USER_PRIMITIVES

    builder = library.builder

    def f(name):
        return builder.field(builder.use("F_" + name), "func")

    def t(name):
        return library.type_(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, f(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(library, f, t, group),
        *exports_schema(library, f, t, group, USER_PRIMITIVES, lambda: []),
        entry("prims", group("prim", PRIMITIVES)),
        *exports_fields(library, f, t, group, USER_PRIMITIVES),
        entry(
            "expr",
            builder.record(
                entry("type", t("expr")),
                entry("view_type", t("expr_view")),
                *[entry(tag, f(tag)) for tag, _, _ in LITERALS],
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
        *exports_ops(library, f, t, group, BINARY_OPERATORS, ORDERS, PREFIX_OPERATORS),
        entry("json_kind", group("json_kind", JSON_KINDS)),
        *exports_frames(library, f, t, group),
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
        *exports_select_body(library, f, t, group),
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
        *exports_tail(library, f, t, group),
        entry("json_kind_type", t("json_kind")),
        *exports_results(library, f, t, group),
    )
