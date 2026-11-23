"""good-ormning-mariadb.atz, query part: the statements of `mariadb/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`mariadb/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL (text pieces between the parameter markers' arguments), the parameters (the
crate's `rust_args`) and the result columns."""

from functools import partial

from ..eco_mb import entry
from .query_common import (
    table_ref_debug,
    unknown_table,
    add_returns,
    column_checks,
    dup_check,
    field_refs,
    new_defaulted,
    pusher,
    query_errs,
    query_head,
    returning,
    returning_count_check,
    returning_one,
    set_pairs,
    setter,
    where_clause,
)
from . import mariadb_expr
from .common import contains, text, tid, tok, ts
from .expr_common import built, empty_built, one_bt, pp
from .mariadb_expr import MARKER, cerr, simple
from .mariadb_schema import FIELD_FNS, FK_ACTIONS, PRIMS, TYPE_FNS
from .schema_common import SEP

RES_COUNTS = [("many", "Many"), ("maybe_one", "MaybeOne"), ("none", "None"), ("one", "One")]
JOIN_TYPES = ["comma", "cross", "inner", "left", "right"]
JUNCTIONS = [
    ("except", "except"),
    ("except_all", "except all"),
    ("intersect", "intersect"),
    ("intersect_all", "intersect all"),
    ("union", "union"),
    ("union_all", "union all"),
]
LOCKS = [
    ("for_update", "for update"),
    ("for_update_nowait", "for update nowait"),
    ("for_update_skip_locked", "for update skip locked"),
]


# the fields of a new `select` (`new_select`)
SELECT_FIELDS = [
    ("distinct", "false"),
    ("fetch", ("opt", "select_fetch")),
    ("first", ("opt", "select")),
    ("group", ("list", "expr")),
    ("having", ("opt", "expr")),
    ("join", ("list", "join")),
    ("junctions", ("list", "junction")),
    ("limit", ("opt", "expr")),
    ("lock", ("opt", "select_lock")),
    ("offset", ("opt", "expr")),
    ("order", ("list", "order_by")),
    ("returning", ("list", "returning")),
    ("table", "src"),
    ("where_", ("opt", "expr")),
    ("windows", ("list", "named_window")),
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
    builder = L.builder
    declare_constructors(L)
    L.enum("res_count", [t for t, _ in RES_COUNTS])
    L.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    L.enum("join_type", JOIN_TYPES)
    L.union("join_condition", [("natural", None), ("on", "expr"), ("using", ("list", "str"))])
    L.record(
        "unnest_source",
        [("param", "str"), ("types", ("list", "type")), ("with_ordinality", "bool"), ("columns", ("list", "str"))],
    )
    L.union("join_source", [("empty", None), ("subsel", "select"), ("table", "str"), ("unnest", "unnest_source")])
    L.record("named_source", [("alias", ("opt", "str")), ("source", "join_source")])
    L.record("join", [("condition", ("opt", "join_condition")), ("source", "named_source"), ("type", "join_type")])
    # a `using`/natural join's merged column: its name and the left and right bindings
    L.record("merged_col", [("col", "str"), ("left", "binding"), ("right", "binding")])
    L.enum("junction_op", [t for t, _ in JUNCTIONS])
    L.record("junction", [("body", "query_body"), ("op", "junction_op")])
    L.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    L.obj("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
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
    L.union("insert_conflict", [("duplicate_key_update", ("list", "set_pair")), ("replace", None)])
    L.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    L.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    L.union("insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))])
    L.record("select_fetch", [("quantity", ("opt", "expr")), ("with_ties", "bool")])
    L.enum("select_lock", [t for t, _ in LOCKS])
    L.record("named_window", [("name", "str"), ("spec", "window_spec")])
    L.obj(
        "select",
        [
            ("distinct", "bool"),
            ("fetch", ("opt", "select_fetch")),
            ("first", ("opt", "select")),
            ("group", ("list", "expr")),
            ("having", ("opt", "expr")),
            ("join", ("list", "join")),
            ("junctions", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("lock", ("opt", "select_lock")),
            ("offset", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "named_source"),
            ("where_", ("opt", "expr")),
            ("windows", ("list", "named_window")),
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
            ("ignore", "bool"),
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
            ("join", ("list", "join")),
            ("limit", ("opt", "expr")),
            ("order", ("list", "order_by")),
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
            ("join", ("list", "join")),
            ("limit", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "str"),
            ("targets", ("list", "str")),
            ("where_", ("opt", "expr")),
        ],
        getter_prefix="get_",
    )
    L.record(
        "query", [("name", "str"), ("body", "query_body"), ("res_count", "res_count"), ("res_name", ("opt", "str"))]
    )
    L.record("column", [("name", "str"), ("type", "type")])
    # the SQL split at the parameter markers: text pieces alternating with the markers' arguments (a single
    # parameter's `?`, a list parameter's `in` list, an unnest's table), starting and ending with text
    L.union("query_part", [("text", "str"), ("arg", "query_arg")])
    L.record(
        "query_out",
        [
            ("name", "str"),
            ("parts", ("list", "query_part")),
            ("args", ("list", "arg_decl")),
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
    for tag, _ in JUNCTIONS:
        L.func("junction_op_" + tag, "()", "junction_op", lambda tag=tag: [L.ret(L.var("junction_op", tag))])
    for tag, _ in LOCKS:
        L.func("select_lock_" + tag, "()", "select_lock", lambda tag=tag: [L.ret(L.var("select_lock", tag))])
    L.func("insert_conflict_replace", "()", "insert_conflict", lambda: [L.ret(L.var("insert_conflict", "replace"))])

    declare_clauses(L)
    declare_select(L)
    declare_statements(L)
    declare_builders(L)
    declare_generate(L)


# ---- shorthands


def field_ref_debug(L, f):
    return L.cat(
        "FieldRef { field_id: ",
        mariadb_expr.quoted(L, L.builder.field(f, "field_id")),
        ", table_id: ",
        mariadb_expr.quoted(L, L.builder.field(f, "table_id")),
        " }",
    )


def mk_binding(L, id_, table_id):
    return L.mk("binding", entry("id", id_), entry("table_id", table_id))


def bkey(L, b):
    return L.cat(L.builder.field(b, "table_id"), SEP, L.builder.field(b, "id"))


def build(L, c, pth, sc, x):
    return L.call("expr_build", L.builder.tuple(c, pth, sc, x))


def has_table(L, c, k):
    return L.builder.call_method(L.g(c, "tables"), "has", k)


def lookup_table(L, c, k):
    return L.builder.call_method(L.g(c, "tables"), "get", k)


def put(L, sc, b, t):
    return L.call("scope_put", L.builder.tuple(sc, b, t))


def first_where(L, list_, name, cond, value, spec):
    """The option of `value` for the first element `name` of `list_` where `cond` holds."""
    builder = L.builder
    lbl = L.label("fw")
    return builder.module_builder.labeled(
        lbl,
        builder.sequence(
            L.each(list_, name, L.if_(cond, builder.module_builder.return_to(lbl, L.some(spec, value)))),
            builder.module_builder.return_to(lbl, L.none(spec)),
        ),
    )


def counted(L, name, list_, var, *stmts):
    """`for (name, var) in list_.enumerate()`: `name` is the index."""
    builder = L.builder
    return builder.sequence(
        L.cell(name + "_i", L.int_(0)),
        L.each(
            list_,
            var,
            builder.let(name, L.cv(name + "_i")),
            L.cset(name + "_i", L.add(L.cv(name + "_i"), L.int_(1))),
            *stmts,
        ),
    )


def comma(L, out, i):
    return L.if_(L.lt(L.int_(0), i), ts(L, out, ","))


def order_clause(L, out, c, pth, orders, scope):
    builder = L.builder
    return L.if_(
        L.lt(L.int_(0), L.len_(orders)),
        ts(L, out, "order by"),
        counted(
            L,
            "oi",
            orders,
            "ob",
            builder.let("opath", pp(L, pth, "Order by clause ", L.to_s(builder.use("oi")))),
            comma(L, out, builder.use("oi")),
            builder.let("obb", build(L, c, builder.use("opath"), scope, builder.field(builder.use("ob"), "expr"))),
            ts(L, out, builder.field(builder.use("obb"), "sql")),
            ts(L, out, L.call("order_sql", builder.field(builder.use("ob"), "order"))),
        ),
    )


def group_scope(L, scope, out_type):
    """`scope` plus the outputs (by their local name) whose name no scope key has."""
    builder = L.builder
    return [
        builder.let("group_scope", L.call("scope_clone", scope)),
        L.each(
            out_type,
            "gt",
            L.if_(
                L.and_(
                    L.not_(L.eq(builder.field(builder.use("gt"), "binding", "id"), L.s(""))),
                    L.not_(
                        contains(
                            L,
                            L.g(scope, "entries"),
                            lambda x: builder.field(x, "binding", "id"),
                            builder.field(builder.use("gt"), "binding", "id"),
                        )
                    ),
                ),
                put(
                    L,
                    builder.use("group_scope"),
                    mk_binding(L, builder.field(builder.use("gt"), "binding", "id"), L.s("")),
                    builder.field(builder.use("gt"), "type"),
                ),
            ),
        ),
    ]


def group_having(L, out, c, pth, group, having):
    builder = L.builder
    return builder.sequence(
        L.if_(
            L.lt(L.int_(0), L.len_(group)),
            ts(L, out, "group by"),
            counted(
                L,
                "gi",
                group,
                "gx",
                builder.let("gpath", pp(L, pth, "Group by clause ", L.to_s(builder.use("gi")))),
                comma(L, out, builder.use("gi")),
                builder.let("gb", build(L, c, builder.use("gpath"), builder.use("group_scope"), builder.use("gx"))),
                ts(L, out, builder.field(builder.use("gb"), "sql")),
            ),
        ),
        builder.match_of(
            having,
            "hv",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    ts(L, out, "having"),
                    builder.let("hpath", pp(L, pth, "Having")),
                    builder.let("hb", build(L, c, builder.use("hpath"), builder.use("group_scope"), builder.use("hv"))),
                    L.call(
                        "check_bool", builder.tuple(c, builder.use("hpath"), builder.field(builder.use("hb"), "type"))
                    ),
                    ts(L, out, builder.field(builder.use("hb"), "sql")),
                ),
            ),
        ),
    )


def junctions_clause(L, out, c, pth, junctions):
    """The junctions, each checked against (and refining) the cell `ot`."""
    builder = L.builder
    return counted(
        L,
        "jni",
        junctions,
        "jn",
        builder.let("jnpath", pp(L, pth, "Junction ", L.to_s(builder.use("jni")))),
        ts(L, out, L.match(builder.field(builder.use("jn"), "op"), "_", [(t, L.s(s)) for t, s in JUNCTIONS])),
        builder.let(
            "jnb",
            L.call(
                "query_body_build",
                builder.tuple(
                    builder.field(builder.use("jn"), "body"), c, builder.use("jnpath"), L.var("res_count", "many")
                ),
            ),
        ),
        L.cset(
            "ot",
            L.call(
                "check_general_same",
                builder.tuple(c, builder.use("jnpath"), L.cv("ot"), builder.field(builder.use("jnb"), "type")),
            ),
        ),
        ts(L, out, "("),
        ts(L, out, builder.field(builder.use("jnb"), "sql")),
        ts(L, out, ")"),
    )


# ---- utils.rs


def declare_clauses(L):
    builder = L.builder
    c, pth = L.a(0), L.a(1)

    def returning_values():
        c, pth, scope, out, outputs, rc = [L.a(i) for i in range(6)]
        return [
            builder.let("fields", L.new_list("bt")),
            counted(
                L,
                "ri",
                outputs,
                "r",
                builder.module_builder.labeled(
                    "ro",
                    builder.sequence(
                        comma(L, out, builder.use("ri")),
                        builder.let("rpath", pp(L, pth, "Returning ", L.to_s(builder.use("ri")))),
                        *returning_one(
                            L,
                            c,
                            scope,
                            out,
                            lambda: L.m(c, "errs"),
                            lambda: mk_binding(
                                L,
                                builder.field(builder.use("fv"), "field_id"),
                                builder.field(builder.use("fv"), "table_id"),
                            ),
                        ),
                    ),
                ),
            ),
            returning_count_check(L, rc, partial(cerr, L, c, pth)),
            L.ret(builder.use("fields")),
        ]

    rv_args = ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "returning"), "res_count")
    L.func("returning_values_build", rv_args, ("list", "bt"), returning_values)
    L.func(
        "returning_build",
        rv_args,
        ("list", "bt"),
        lambda: [
            L.if_(L.lt(L.int_(0), L.len_(L.a(4))), ts(L, L.a(3), "returning")),
            L.ret(L.call("returning_values_build", builder.tuple(*[L.a(i) for i in range(6)]))),
        ],
    )

    # the field of the table `key` (its info `info`) a field ref names (the crate's `fields.get(&field_ref)`)
    L.func(
        "table_field_of",
        ("tup", "str", "table_info", "field_ref"),
        ("opt", "field_info"),
        lambda: [
            L.ret(
                L.cond(
                    L.eq(builder.field(L.a(2), "table_id"), L.a(0)),
                    L.call("table_info_field", builder.tuple(L.a(1), builder.field(L.a(2), "field_id"))),
                    L.none("field_info"),
                )
            )
        ],
    )

    def set_build():
        c, pth, scope, out, values, qualify = [L.a(i) for i in range(6)]
        return [
            counted(
                L,
                "si",
                values,
                "sp",
                builder.module_builder.labeled(
                    "sl",
                    builder.sequence(
                        builder.let("spath", pp(L, pth, "Set field ", L.to_s(builder.use("si")))),
                        comma(L, out, builder.use("si")),
                        builder.let("sf", builder.field(builder.use("sp"), "field")),
                        builder.let(
                            "alias_some",
                            builder.call_method(
                                L.g(c, "table_aliases"), "has", builder.field(builder.use("sf"), "table_id")
                            ),
                        ),
                        builder.let(
                            "tref",
                            L.cond(
                                builder.use("alias_some"),
                                builder.call_method(
                                    L.g(c, "table_aliases"), "get", builder.field(builder.use("sf"), "table_id")
                                ),
                                builder.field(builder.use("sf"), "table_id"),
                            ),
                        ),
                        L.if_(
                            L.not_(has_table(L, c, builder.use("tref"))),
                            cerr(
                                L,
                                c,
                                builder.use("spath"),
                                "Set field ",
                                field_ref_debug(L, builder.use("sf")),
                                " is in an unknown table",
                            ),
                            builder.module_builder.return_label("sl"),
                        ),
                        builder.let("tinfo", lookup_table(L, c, builder.use("tref"))),
                        builder.match_of(
                            L.call(
                                "table_info_field",
                                builder.tuple(builder.use("tinfo"), builder.field(builder.use("sf"), "field_id")),
                            ),
                            "fi",
                            None,
                            (
                                "none",
                                cerr(
                                    L,
                                    c,
                                    builder.use("spath"),
                                    "Set field ",
                                    field_ref_debug(L, builder.use("sf")),
                                    " is not known",
                                ),
                            ),
                            (
                                "some",
                                builder.sequence(
                                    L.if_(
                                        qualify,
                                        L.ifel(
                                            builder.use("alias_some"),
                                            [tid(L, out, builder.field(builder.use("sf"), "table_id"))],
                                            [tid(L, out, L.g(builder.use("tinfo"), "sql_name"))],
                                        ),
                                        ts(L, out, "."),
                                    ),
                                    tid(L, out, builder.field(builder.use("fi"), "sql_name")),
                                    ts(L, out, "="),
                                    builder.let(
                                        "vb",
                                        build(
                                            L, c, builder.use("spath"), scope, builder.field(builder.use("sp"), "value")
                                        ),
                                    ),
                                    L.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            L.m(c, "errs"),
                                            builder.use("spath"),
                                            builder.field(builder.use("fi"), "type"),
                                            builder.field(builder.use("vb"), "type"),
                                            L.some("expr", builder.field(builder.use("sp"), "value")),
                                        ),
                                    ),
                                    ts(L, out, builder.field(builder.use("vb"), "sql")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    L.func(
        "set_build", ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "set_pair"), "bool"), None, set_build
    )

    def order_limit_build():
        c, pth, scope, out, orders, limit = [L.a(i) for i in range(6)]
        return [
            order_clause(L, out, c, pth, orders, scope),
            builder.match_of(
                limit,
                "lim",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        L.call("check_limit_arg", builder.tuple(c, pth, builder.use("lim"))),
                        ts(L, out, "limit"),
                        builder.let("lpath", pp(L, pth, "Limit")),
                        builder.let("lb", build(L, c, builder.use("lpath"), scope, builder.use("lim"))),
                        L.call(
                            "check_limit_type",
                            builder.tuple(c, builder.use("lpath"), builder.field(builder.use("lb"), "type")),
                        ),
                        ts(L, out, builder.field(builder.use("lb"), "sql")),
                    ),
                ),
            ),
        ]

    L.func(
        "order_limit_build",
        ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "order_by"), ("opt", "expr")),
        None,
        order_limit_build,
    )

    def cte_field(col, t):
        return L.mk(
            "field_info",
            entry("field_id", builder.field(col, "field_id")),
            entry("has_default", L.false()),
            entry("sql_name", builder.field(col, "sql_name")),
            entry("type", t),
        )

    def got_type(b, k):
        return builder.field(L.get(builder.field(b, "type"), k), "type")

    def with_build():
        w = L.a(2)
        return [
            builder.let("out", tok(L)),
            ts(L, builder.use("out"), "with"),
            L.if_(builder.field(w, "recursive"), ts(L, builder.use("out"), "recursive")),
            counted(
                L,
                "ci",
                builder.field(w, "ctes"),
                "cte",
                comma(L, builder.use("out"), builder.use("ci")),
                builder.let("cpath", pp(L, pth, "CTE ", L.to_s(builder.use("ci")))),
                builder.let("cols", L.g(builder.use("cte"), "columns")),
                builder.let("ctid", L.g(builder.use("cte"), "table_id")),
                tid(L, builder.use("out"), builder.use("ctid")),
                ts(L, builder.use("out"), "("),
                counted(
                    L,
                    "coli",
                    builder.use("cols"),
                    "col",
                    comma(L, builder.use("out"), builder.use("coli")),
                    tid(L, builder.use("out"), builder.field(builder.use("col"), "sql_name")),
                ),
                ts(L, builder.use("out"), ")"),
                ts(L, builder.use("out"), "as"),
                ts(L, builder.use("out"), "("),
                L.if_(
                    builder.field(w, "recursive"),
                    builder.let("real_errs", L.m(c, "errs")),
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
                                L.push(builder.use("rfields"), cte_field(builder.use("col"), builder.use("want"))),
                            ),
                            (
                                "none",
                                L.if_(
                                    L.lt(builder.use("k"), L.len_(builder.field(builder.use("first"), "type"))),
                                    L.push(
                                        builder.use("rfields"),
                                        cte_field(builder.use("col"), got_type(builder.use("first"), builder.use("k"))),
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
                                                "check_assignable_expr",
                                                builder.tuple(
                                                    L.m(c, "errs"),
                                                    pp(
                                                        L,
                                                        builder.use("cpath"),
                                                        "Select return ",
                                                        L.to_s(builder.use("k")),
                                                    ),
                                                    builder.use("want"),
                                                    one_bt(L, got_type(builder.use("bb"), builder.use("k"))),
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
                                        L.some("type", got_type(builder.use("bb"), builder.use("k"))),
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
                        ("some", L.push(builder.use("fields"), cte_field(builder.use("col"), builder.use("ct2")))),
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
                ts(L, builder.use("out"), builder.field(builder.use("bb"), "sql")),
                ts(L, builder.use("out"), ")"),
            ),
            L.ret(text(L, builder.use("out"))),
        ]

    L.func("with_build", ("tup", "qctx", ("list", "str"), "with"), "str", with_build)

    # every scope entry made optional (a right join)
    L.func(
        "scope_opt_all",
        "scope",
        None,
        lambda: [
            builder.let("ents", L.g(builder.use("arg"), "entries")),
            L.range_(
                L.len_(builder.use("ents")),
                "k",
                builder.let("ent", L.get(builder.use("ents"), builder.use("k"))),
                L.lset(
                    builder.use("ents"),
                    builder.use("k"),
                    L.mk(
                        "bt",
                        entry("binding", builder.field(builder.use("ent"), "binding")),
                        entry("type", mariadb_expr.with_opt(L, builder.field(builder.use("ent"), "type"), L.true())),
                    ),
                ),
            ),
        ],
    )


# ---- select.rs, select_body.rs


def declare_select(L):
    builder = L.builder

    def opt_bt(x):
        return L.mk(
            "bt",
            entry("binding", builder.field(x, "binding")),
            entry("type", mariadb_expr.with_opt(L, builder.field(x, "type"), L.true())),
        )

    def build_joins():
        c, pth, joins, scope = L.a(0), L.a(1), L.a(2), L.a(3)
        cond = builder.field(builder.use("je"), "condition")
        jtype = builder.field(builder.use("je"), "type")
        src_types = builder.field(builder.use("src"), "type")

        def visible_left(name):
            """The first scope key named `name` of a table, not hidden."""
            return first_where(
                L,
                L.g(scope, "entries"),
                "lk",
                L.and_(
                    L.eq(builder.field(builder.use("lk"), "binding", "id"), name),
                    L.not_(L.eq(builder.field(builder.use("lk"), "binding", "table_id"), L.s(""))),
                    L.not_(
                        contains(
                            L, builder.use("hidden"), lambda x: x, bkey(L, builder.field(builder.use("lk"), "binding"))
                        )
                    ),
                ),
                builder.field(builder.use("lk"), "binding"),
                "binding",
            )

        def merged(col, left, right):
            return L.push(
                builder.use("merged"), L.mk("merged_col", entry("col", col), entry("left", left), entry("right", right))
            )

        return [
            builder.let("out", tok(L)),
            builder.let("hidden", L.new_list("str")),
            counted(
                L,
                "ji",
                joins,
                "je",
                builder.let("jpath", pp(L, pth, "Join ", L.to_s(builder.use("ji")))),
                builder.let(
                    "natural", L.match(cond, "jc", [("some", L.is_tag(builder.use("jc"), ["natural"]))], L.false())
                ),
                L.if_(
                    L.is_tag(jtype, ["comma"]),
                    L.each(
                        L.g(scope, "entries"),
                        "hk",
                        L.push(builder.use("hidden"), bkey(L, builder.field(builder.use("hk"), "binding"))),
                    ),
                ),
                L.if_(
                    builder.use("natural"),
                    L.if_(
                        L.is_tag(jtype, ["comma", "cross"]),
                        cerr(L, c, builder.use("jpath"), "Natural joins can't be comma or cross joins"),
                    ),
                    ts(L, builder.use("out"), "natural"),
                ),
                ts(
                    L,
                    builder.use("out"),
                    L.match(
                        jtype,
                        "_",
                        [
                            ("comma", L.s(",")),
                            ("inner", L.cond(builder.use("natural"), L.s("join"), L.s("inner join"))),
                            ("left", L.s("left join")),
                            ("right", L.s("right join")),
                            ("cross", L.s("cross join")),
                        ],
                    ),
                ),
                L.if_(
                    L.and_(L.is_tag(jtype, ["left", "right"]), L.not_(L.is_some(cond))),
                    cerr(L, c, builder.use("jpath"), "MariaDB requires `on` or `using` for left and right joins"),
                ),
                builder.let(
                    "src",
                    L.call(
                        "named_source_build",
                        builder.tuple(c, builder.use("jpath"), builder.field(builder.use("je"), "source")),
                    ),
                ),
                ts(L, builder.use("out"), builder.field(builder.use("src"), "sql")),
                builder.let("merged", L.new_list("merged_col")),
                builder.match_of(
                    cond,
                    "jc",
                    builder.sequence(),
                    (
                        "some",
                        builder.match_of(
                            builder.use("jc"),
                            "jcv",
                            builder.sequence(),
                            (
                                "using",
                                L.each(
                                    builder.use("jcv"),
                                    "col",
                                    builder.let("left", visible_left(builder.use("col"))),
                                    builder.let(
                                        "right",
                                        first_where(
                                            L,
                                            src_types,
                                            "rk",
                                            L.eq(builder.field(builder.use("rk"), "binding", "id"), builder.use("col")),
                                            builder.field(builder.use("rk"), "binding"),
                                            "binding",
                                        ),
                                    ),
                                    builder.match_of(
                                        builder.use("left"),
                                        "lb",
                                        None,
                                        (
                                            "none",
                                            cerr(
                                                L,
                                                c,
                                                builder.use("jpath"),
                                                "Join `using` column ",
                                                builder.use("col"),
                                                " isn't in any table on the left",
                                            ),
                                        ),
                                        (
                                            "some",
                                            builder.match_of(
                                                builder.use("right"),
                                                "rb",
                                                None,
                                                (
                                                    "none",
                                                    cerr(
                                                        L,
                                                        c,
                                                        builder.use("jpath"),
                                                        "Join `using` column ",
                                                        builder.use("col"),
                                                        " isn't in the joined table",
                                                    ),
                                                ),
                                                (
                                                    "some",
                                                    merged(builder.use("col"), builder.use("lb"), builder.use("rb")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "natural",
                                L.each(
                                    src_types,
                                    "nr",
                                    builder.match_of(
                                        visible_left(builder.field(builder.use("nr"), "binding", "id")),
                                        "lb",
                                        None,
                                        ("none", builder.sequence()),
                                        (
                                            "some",
                                            merged(
                                                builder.field(builder.use("nr"), "binding", "id"),
                                                builder.use("lb"),
                                                builder.field(builder.use("nr"), "binding"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    jtype,
                    "_",
                    None,
                    *[
                        (
                            t,
                            L.each(
                                src_types,
                                "nf",
                                put(
                                    L,
                                    scope,
                                    builder.field(builder.use("nf"), "binding"),
                                    builder.field(builder.use("nf"), "type"),
                                ),
                            ),
                        )
                        for t in ["comma", "inner", "cross"]
                    ],
                    (
                        "left",
                        L.each(
                            src_types,
                            "nf",
                            put(
                                L,
                                scope,
                                builder.field(builder.use("nf"), "binding"),
                                builder.field(opt_bt(builder.use("nf")), "type"),
                            ),
                        ),
                    ),
                    (
                        "right",
                        builder.sequence(
                            L.call("scope_opt_all", scope),
                            L.each(
                                src_types,
                                "nf",
                                put(
                                    L,
                                    scope,
                                    builder.field(builder.use("nf"), "binding"),
                                    builder.field(builder.use("nf"), "type"),
                                ),
                            ),
                        ),
                    ),
                ),
                L.each(
                    builder.use("merged"),
                    "mc",
                    builder.match_of(
                        L.call(
                            "scope_get",
                            builder.tuple(
                                scope,
                                L.cond(
                                    L.is_tag(jtype, ["right"]),
                                    builder.field(builder.use("mc"), "right"),
                                    builder.field(builder.use("mc"), "left"),
                                ),
                            ),
                        ),
                        "mt",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            put(
                                L,
                                scope,
                                mk_binding(L, builder.field(builder.use("mc"), "col"), L.s("")),
                                builder.use("mt"),
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    cond,
                    "jc",
                    builder.sequence(),
                    (
                        "some",
                        builder.match_of(
                            builder.use("jc"),
                            "jcv",
                            builder.sequence(),
                            (
                                "on",
                                builder.sequence(
                                    ts(L, builder.use("out"), "on"),
                                    builder.let("on_scope", L.call("scope_new")),
                                    L.each(
                                        L.g(scope, "entries"),
                                        "ok",
                                        L.if_(
                                            L.not_(
                                                contains(
                                                    L,
                                                    builder.use("hidden"),
                                                    lambda x: x,
                                                    bkey(L, builder.field(builder.use("ok"), "binding")),
                                                )
                                            ),
                                            put(
                                                L,
                                                builder.use("on_scope"),
                                                builder.field(builder.use("ok"), "binding"),
                                                builder.field(builder.use("ok"), "type"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "onb",
                                        build(
                                            L,
                                            c,
                                            pp(L, builder.use("jpath"), "On"),
                                            builder.use("on_scope"),
                                            builder.use("jcv"),
                                        ),
                                    ),
                                    L.call(
                                        "check_bool",
                                        builder.tuple(
                                            c, builder.use("jpath"), builder.field(builder.use("onb"), "type")
                                        ),
                                    ),
                                    ts(L, builder.use("out"), builder.field(builder.use("onb"), "sql")),
                                ),
                            ),
                            (
                                "using",
                                builder.sequence(
                                    ts(L, builder.use("out"), "using ("),
                                    counted(
                                        L,
                                        "ui",
                                        builder.use("jcv"),
                                        "uc",
                                        comma(L, builder.use("out"), builder.use("ui")),
                                        tid(L, builder.use("out"), builder.use("uc")),
                                    ),
                                    ts(L, builder.use("out"), ")"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(text(L, builder.use("out"))),
        ]

    L.func("joins_build", ("tup", "qctx", ("list", "str"), ("list", "join"), "scope"), "str", build_joins)

    def unnest_case():
        c, pth = L.a(0), L.a(1)
        u = builder.use("js")
        return L.val(
            builder.let("upath", pp(L, pth, "Unnest (", builder.field(u, "param"), ")")),
            builder.match_of(
                builder.field(L.a(2), "alias"),
                "ual",
                None,
                (
                    "none",
                    builder.sequence(
                        cerr(L, c, builder.use("upath"), "MariaDB requires derived tables to have an alias"),
                        L.ret(empty_built(L)),
                    ),
                ),
                ("some", builder.sequence()),
            ),
            builder.let("ualias", L.unwrap(builder.field(L.a(2), "alias"), "unnest alias")),
            L.if_(
                L.not_(
                    L.call(
                        "list_param_values",
                        builder.tuple(c, builder.use("upath"), builder.field(u, "param"), builder.field(u, "types")),
                    )
                ),
                L.ret(empty_built(L)),
            ),
            builder.let("utypes", L.new_list("type")),
            L.each(builder.field(u, "types"), "ut", L.push(builder.use("utypes"), builder.use("ut"))),
            builder.let("names", L.new_list("str")),
            L.ifel(
                L.eq(L.len_(builder.use("utypes")), L.int_(1)),
                [L.push(builder.use("names"), builder.use("ualias"))],
                [L.range_(L.len_(builder.use("utypes")), "k", L.push(builder.use("names"), L.s("unnest")))],
            ),
            L.if_(
                builder.field(u, "with_ordinality"),
                L.push(builder.use("utypes"), simple(L, "i64")),
                L.push(builder.use("names"), L.s("ordinality")),
            ),
            L.if_(
                L.lt(L.len_(builder.use("names")), L.len_(builder.field(u, "columns"))),
                cerr(
                    L,
                    c,
                    builder.use("upath"),
                    "unnest has ",
                    L.to_s(L.len_(builder.use("names"))),
                    " columns but ",
                    L.to_s(L.len_(builder.field(u, "columns"))),
                    " aliases were given",
                ),
            ),
            L.range_(
                L.len_(builder.use("names")),
                "k",
                L.if_(
                    L.lt(builder.use("k"), L.len_(builder.field(u, "columns"))),
                    L.lset(
                        builder.use("names"), builder.use("k"), L.get(builder.field(u, "columns"), builder.use("k"))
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
                            builder.use("upath"),
                            "unnest has multiple columns named ",
                            mariadb_expr.quoted(L, builder.use("n")),
                            ", give them column aliases",
                        )
                    ],
                    [L.push(builder.use("seen"), builder.use("n"))],
                ),
            ),
            builder.let(
                "qi",
                L.m(
                    c,
                    "push_query_arg",
                    L.var(
                        "query_arg",
                        "table",
                        L.mk(
                            "query_arg_table",
                            entry("name", builder.field(u, "param")),
                            entry("templates", L.call("list_param_templates", builder.field(u, "types"))),
                            entry("names", builder.use("names")),
                            entry("with_ordinality", builder.field(u, "with_ordinality")),
                        ),
                    ),
                ),
            ),
            ts(L, builder.use("out"), L.cat(MARKER, "T", L.to_s(builder.use("qi")), MARKER)),
            builder.let("ufields", L.new_list("bt")),
            L.range_(
                L.len_(builder.use("names")),
                "k",
                L.push(
                    builder.use("ufields"),
                    L.mk(
                        "bt",
                        entry("binding", mk_binding(L, L.get(builder.use("names"), builder.use("k")), L.s(""))),
                        entry("type", L.get(builder.use("utypes"), builder.use("k"))),
                    ),
                ),
            ),
            builder.use("ufields"),
        )

    def named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            builder.let("out", tok(L)),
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
                                L.if_(
                                    L.not_(L.is_some(builder.field(src, "alias"))),
                                    cerr(L, c, pth, "MariaDB requires derived tables to have an alias"),
                                ),
                                builder.let(
                                    "sb",
                                    L.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("js"),
                                            c,
                                            pp(L, pth, "From subselect"),
                                            L.var("res_count", "many"),
                                        ),
                                    ),
                                ),
                                ts(L, builder.use("out"), "("),
                                ts(L, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                                ts(L, builder.use("out"), ")"),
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
                                        pp(L, pth, "From"),
                                        "No table with id ",
                                        table_ref_debug(L, builder.use("js")),
                                        " in version",
                                    ),
                                    L.ret(empty_built(L)),
                                ),
                                builder.let("info", lookup_table(L, c, builder.use("js"))),
                                tid(L, builder.use("out"), L.g(builder.use("info"), "sql_name")),
                                builder.let("tfs", L.new_list("bt")),
                                L.each(
                                    L.g(builder.use("info"), "fields"),
                                    "tf",
                                    L.push(
                                        builder.use("tfs"),
                                        L.mk(
                                            "bt",
                                            entry(
                                                "binding",
                                                mk_binding(
                                                    L, builder.field(builder.use("tf"), "field_id"), builder.use("js")
                                                ),
                                            ),
                                            entry("type", builder.field(builder.use("tf"), "type")),
                                        ),
                                    ),
                                ),
                                builder.use("tfs"),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                        ("unnest", unnest_case()),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(src, "alias"),
                "al",
                None,
                ("none", L.ret(built(L, builder.use("fields"), text(L, builder.use("out"))))),
                (
                    "some",
                    builder.sequence(
                        ts(L, builder.use("out"), "as"),
                        tid(L, builder.use("out"), builder.use("al")),
                        L.if_(
                            L.is_tag(builder.field(src, "source"), ["table"]),
                            builder.call_method(
                                L.g(c, "table_aliases"), "put", builder.tuple(builder.use("al"), builder.use("tkey"))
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
                                        mk_binding(
                                            L, builder.field(builder.use("af"), "binding", "id"), builder.use("al")
                                        ),
                                    ),
                                    entry("type", builder.field(builder.use("af"), "type")),
                                ),
                            ),
                        ),
                        L.ret(built(L, builder.use("aliased"), text(L, builder.use("out")))),
                    ),
                ),
            ),
        ]

    L.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def limit_offset(q, c, pth, out, scope, g, select):
        """`limit`/`offset`: the select checks the limit type, the select body compares with i64."""
        stmts = []
        for clause, label in [("limit", "limit" if select else "Limit"), ("offset", "offset" if select else "Offset")]:
            if select:
                check = L.call(
                    "check_limit_type", builder.tuple(c, builder.use("lpath"), builder.field(builder.use("lb"), "type"))
                )
            else:
                check = L.drop(
                    L.call(
                        "check_general_same",
                        builder.tuple(
                            c,
                            builder.use("lpath"),
                            builder.field(builder.use("lb"), "type"),
                            one_bt(L, simple(L, "i64")),
                        ),
                    )
                )
            stmts.append(
                builder.match_of(
                    g(clause),
                    "lo",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            L.call("check_limit_arg", builder.tuple(c, pth, builder.use("lo"))),
                            ts(L, out, clause),
                            builder.let("lpath", pp(L, pth, label)),
                            builder.let("lb", build(L, c, builder.use("lpath"), scope, builder.use("lo"))),
                            check,
                            ts(L, out, builder.field(builder.use("lb"), "sql")),
                            *([L.if_(L.not_(L.is_some(g("limit"))), ts(L, out, "rows"))] if clause == "offset" else []),
                        ),
                    ),
                )
            )
        return stmts

    def select_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

        def g(f):
            return L.g(q, "get_" + f)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let(
                "with_text",
                L.match(
                    g("with"),
                    "w",
                    [("some", L.some("str", L.call("with_build", builder.tuple(c, pth, builder.use("w")))))],
                    L.none("str"),
                ),
            ),
            builder.let("out", tok(L)),
            builder.let("scope", L.call("scope_new")),
            L.cell("ot", L.new_list("bt")),
            builder.match_of(
                g("first"),
                "first",
                None,
                (
                    "some",
                    builder.sequence(
                        L.if_(
                            L.or_(
                                L.not_(L.is_tag(builder.field(g("table"), "source"), ["empty"])),
                                L.lt(L.int_(0), L.len_(g("returning"))),
                            ),
                            cerr(L, c, pth, "A select with a first query can't have its own source or outputs"),
                        ),
                        builder.let(
                            "fb",
                            L.call(
                                "select_build",
                                builder.tuple(builder.use("first"), c, pp(L, pth, "First"), L.var("res_count", "many")),
                            ),
                        ),
                        ts(L, out, "("),
                        ts(L, out, builder.field(builder.use("fb"), "sql")),
                        ts(L, out, ")"),
                        L.cset("ot", builder.field(builder.use("fb"), "type")),
                    ),
                ),
                (
                    "none",
                    builder.sequence(
                        builder.let("src", L.call("named_source_build", builder.tuple(c, pth, g("table")))),
                        L.each(
                            builder.field(builder.use("src"), "type"),
                            "sf",
                            put(
                                L,
                                scope,
                                builder.field(builder.use("sf"), "binding"),
                                builder.field(builder.use("sf"), "type"),
                            ),
                        ),
                        builder.let("joins", L.call("joins_build", builder.tuple(c, pth, g("join"), scope))),
                        ts(L, out, "select"),
                        L.if_(g("distinct"), ts(L, out, "distinct")),
                        L.if_(
                            L.eq(L.len_(g("returning")), L.int_(0)),
                            cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
                        ),
                        L.cset(
                            "ot",
                            L.call("returning_values_build", builder.tuple(c, pth, scope, out, g("returning"), rc)),
                        ),
                        L.if_(
                            L.not_(L.is_tag(builder.field(g("table"), "source"), ["empty"])),
                            ts(L, out, "from"),
                            ts(L, out, builder.field(builder.use("src"), "sql")),
                            ts(L, out, builder.use("joins")),
                        ),
                        where_clause(L, out, c, pth, g("where_"), scope),
                        *group_scope(L, scope, L.cv("ot")),
                        group_having(L, out, c, pth, g("group"), g("having")),
                        L.if_(
                            L.lt(L.int_(0), L.len_(g("windows"))),
                            ts(L, out, "window"),
                            counted(
                                L,
                                "wi",
                                g("windows"),
                                "nw",
                                comma(L, out, builder.use("wi")),
                                builder.let(
                                    "wsql",
                                    L.call(
                                        "window_spec_build",
                                        builder.tuple(
                                            c,
                                            pp(L, pth, "Window ", builder.field(builder.use("nw"), "name")),
                                            scope,
                                            builder.field(builder.use("nw"), "spec"),
                                        ),
                                    ),
                                ),
                                tid(L, out, builder.field(builder.use("nw"), "name")),
                                ts(L, out, "as ("),
                                ts(L, out, builder.use("wsql")),
                                ts(L, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("order_scope", L.call("scope_clone", scope)),
            L.each(
                L.cv("ot"),
                "ost",
                L.if_(
                    L.not_(L.eq(builder.field(builder.use("ost"), "binding", "id"), L.s(""))),
                    put(
                        L,
                        builder.use("order_scope"),
                        mk_binding(L, builder.field(builder.use("ost"), "binding", "id"), L.s("")),
                        builder.field(builder.use("ost"), "type"),
                    ),
                ),
            ),
            junctions_clause(L, out, c, pth, g("junctions")),
            order_clause(L, out, c, pth, g("order"), builder.use("order_scope")),
            *limit_offset(q, c, pth, out, scope, g, True),
            builder.match_of(
                g("fetch"),
                "fetch",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        L.if_(L.is_some(g("limit")), cerr(L, c, pth, "A select can't have both `limit` and `fetch`")),
                        L.if_(
                            L.and_(
                                builder.field(builder.use("fetch"), "with_ties"), L.eq(L.len_(g("order")), L.int_(0))
                            ),
                            cerr(L, c, pth, "`fetch ... with ties` requires `order by`"),
                        ),
                        ts(L, out, "fetch first"),
                        builder.match_of(
                            builder.field(builder.use("fetch"), "quantity"),
                            "fq",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(
                                    L.call("check_limit_arg", builder.tuple(c, pth, builder.use("fq"))),
                                    builder.let("fpath", pp(L, pth, "Fetch")),
                                    builder.let("fqb", build(L, c, builder.use("fpath"), scope, builder.use("fq"))),
                                    L.call(
                                        "check_limit_type",
                                        builder.tuple(
                                            c, builder.use("fpath"), builder.field(builder.use("fqb"), "type")
                                        ),
                                    ),
                                    ts(L, out, builder.field(builder.use("fqb"), "sql")),
                                ),
                            ),
                        ),
                        ts(
                            L,
                            out,
                            L.cond(
                                builder.field(builder.use("fetch"), "with_ties"),
                                L.s("rows with ties"),
                                L.s("rows only"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                g("lock"),
                "lk",
                builder.sequence(),
                ("some", ts(L, out, L.match(builder.use("lk"), "_", [(t, L.s(s)) for t, s in LOCKS]))),
            ),
            builder.match_of(
                builder.use("with_text"),
                "wt",
                None,
                ("none", L.ret(built(L, L.cv("ot"), text(L, out)))),
                (
                    "some",
                    builder.sequence(
                        builder.let("wrapped", tok(L)),
                        ts(L, builder.use("wrapped"), builder.use("wt")),
                        ts(L, builder.use("wrapped"), text(L, out)),
                        L.ret(built(L, L.cv("ot"), text(L, builder.use("wrapped")))),
                    ),
                ),
            ),
        ]

    L.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)
    # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`
    L.func(
        "select_computed",
        "select",
        "bool",
        lambda: [
            L.ret(
                L.and_(
                    L.eq(L.len_(L.g(builder.use("arg"), "get_returning")), L.int_(1)),
                    L.call(
                        "is_computed", builder.field(L.get(L.g(builder.use("arg"), "get_returning"), L.int_(0)), "e")
                    ),
                )
            )
        ],
    )

    def select_body_build_internal():
        q, c, inject, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3), L.a(4)

        def g(f):
            return L.g(q, "get_" + f)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let("src", L.call("named_source_build", builder.tuple(c, pth, g("table")))),
            builder.let("scope", L.call("scope_clone", inject)),
            L.each(
                builder.field(builder.use("src"), "type"),
                "sf",
                put(L, scope, builder.field(builder.use("sf"), "binding"), builder.field(builder.use("sf"), "type")),
            ),
            builder.let("joins", L.call("joins_build", builder.tuple(c, pth, g("join"), scope))),
            builder.let("out", tok(L)),
            ts(L, out, "select"),
            L.if_(g("distinct"), ts(L, out, "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            L.cell("ot", L.call("returning_values_build", builder.tuple(c, pth, scope, out, g("returning"), rc))),
            ts(L, out, "from"),
            ts(L, out, builder.field(builder.use("src"), "sql")),
            ts(L, out, builder.use("joins")),
            where_clause(L, out, c, pth, g("where_"), scope),
            *group_scope(L, scope, L.cv("ot")),
            group_having(L, out, c, pth, g("group"), g("having")),
            order_clause(L, out, c, pth, g("order"), scope),
            *limit_offset(q, c, pth, out, scope, g, False),
            builder.let(
                "out2",
                L.cond(
                    L.and_(
                        L.lt(L.int_(0), L.len_(g("junctions"))),
                        L.or_(L.lt(L.int_(0), L.len_(g("order"))), L.is_some(g("limit")), L.is_some(g("offset"))),
                    ),
                    L.val(
                        builder.let("wrapped", tok(L)),
                        ts(L, builder.use("wrapped"), "("),
                        ts(L, builder.use("wrapped"), text(L, out)),
                        ts(L, builder.use("wrapped"), ")"),
                        builder.use("wrapped"),
                    ),
                    out,
                ),
            ),
            junctions_clause(L, builder.use("out2"), c, pth, g("junctions")),
            L.ret(built(L, L.cv("ot"), text(L, builder.use("out2")))),
        ]

    L.func(
        "select_body_build_internal",
        ("tup", "select_body", "qctx", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )


# ---- insert.rs, update.rs, delete.rs


def declare_statements(L):
    builder = L.builder

    def frkey(f):
        return L.cat(builder.field(f, "table_id"), SEP, builder.field(f, "field_id"))

    def table_scope(alias):
        """`scope`: the table's fields, bound under `alias` (an opt str expr) when given."""
        tkey = L.g(L.a(0), "get_table")
        return [
            builder.let("scope", L.call("scope_new")),
            L.each(
                L.g(builder.use("info"), "fields"),
                "tf",
                put(
                    L,
                    builder.use("scope"),
                    mk_binding(
                        L,
                        builder.field(builder.use("tf"), "field_id"),
                        tkey if alias is None else L.match(alias, "al", [("some", builder.use("al"))], tkey),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ]

    def missing_check(c, pth, seen):
        """Errors for the table's non-optional fields without a default not in `seen` (field ref keys)."""
        return L.each(
            L.g(builder.use("info"), "fields"),
            "tf",
            builder.let(
                "tfr",
                L.mk(
                    "field_ref",
                    entry("field_id", builder.field(builder.use("tf"), "field_id")),
                    entry("table_id", builder.use("tkey")),
                ),
            ),
            L.if_(
                L.and_(
                    L.not_(builder.field(builder.use("tf"), "type", "opt")),
                    L.not_(builder.field(builder.use("tf"), "has_default")),
                    L.not_(contains(L, seen, lambda x: x, frkey(builder.use("tfr")))),
                ),
                cerr(
                    L,
                    c,
                    pth,
                    "Field ",
                    field_ref_debug(L, builder.use("tfr")),
                    " is a non-optional field but is missing in insert",
                ),
            ),
        )

    def insert_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

        def g(f):
            return L.g(q, "get_" + f)

        out = builder.use("out")

        def tfield(f):
            return L.call("table_field_of", builder.tuple(builder.use("tkey"), builder.use("info"), f))

        def unknown_field(f):
            return cerr(
                L, c, pth, "Unknown field ", field_ref_debug(L, f), " for insert into ", table_ref_debug(L, g("table"))
            )

        return [
            unknown_table(L, "insert"),
            builder.let("info", lookup_table(L, c, g("table"))),
            builder.let("tkey", g("table")),
            *table_scope(None),
            builder.let("out", tok(L)),
            builder.match_of(
                g("on_conflict"),
                "oc",
                None,
                (
                    "some",
                    builder.match_of(
                        builder.use("oc"),
                        "_",
                        None,
                        (
                            "replace",
                            builder.sequence(
                                L.if_(g("ignore"), cerr(L, c, pth, "`replace` can't be used with `ignore`")),
                                ts(L, out, "replace"),
                            ),
                        ),
                        (
                            "duplicate_key_update",
                            builder.sequence(ts(L, out, "insert"), L.if_(g("ignore"), ts(L, out, "ignore"))),
                        ),
                    ),
                ),
                ("none", builder.sequence(ts(L, out, "insert"), L.if_(g("ignore"), ts(L, out, "ignore")))),
            ),
            ts(L, out, "into"),
            tid(L, out, L.g(builder.use("info"), "sql_name")),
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
                            builder.field(builder.use("src"), "rows"),
                            "sr",
                            L.push(builder.use("rows"), builder.use("sr")),
                        ),
                    ),
                ),
                (
                    "select",
                    builder.sequence(
                        builder.let("scols", builder.field(builder.use("src"), "columns")),
                        builder.let("seen", L.new_list("str")),
                        L.each(
                            builder.use("scols"),
                            "sc",
                            L.ifel(
                                contains(L, builder.use("seen"), lambda x: x, frkey(builder.use("sc"))),
                                [
                                    cerr(
                                        L,
                                        c,
                                        pth,
                                        "Duplicate field ",
                                        field_ref_debug(L, builder.use("sc")),
                                        " in insert",
                                    )
                                ],
                                [L.push(builder.use("seen"), frkey(builder.use("sc")))],
                            ),
                        ),
                        missing_check(c, pth, builder.use("seen")),
                        ts(L, out, "("),
                        L.cell("good", L.true()),
                        counted(
                            L,
                            "ci",
                            builder.use("scols"),
                            "sc",
                            comma(L, out, builder.use("ci")),
                            builder.match_of(
                                tfield(builder.use("sc")),
                                "fi",
                                None,
                                ("none", builder.sequence(unknown_field(builder.use("sc")), L.cset("good", L.false()))),
                                ("some", tid(L, out, builder.field(builder.use("fi"), "sql_name"))),
                            ),
                        ),
                        ts(L, out, ")"),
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
                                L.eq(L.len_(builder.field(builder.use("sb"), "type")), L.len_(builder.use("scols")))
                            ),
                            [
                                cerr(
                                    L,
                                    c,
                                    pth,
                                    "Insert select returns ",
                                    L.to_s(L.len_(builder.field(builder.use("sb"), "type"))),
                                    " columns but ",
                                    L.to_s(L.len_(builder.use("scols"))),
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
                                                tfield(L.get(builder.use("scols"), builder.use("k"))), "insert column"
                                            ),
                                        ),
                                        builder.let("srets", L.g(builder.use("ssel"), "get_returning")),
                                        L.call(
                                            "check_assignable_expr",
                                            builder.tuple(
                                                L.m(c, "errs"),
                                                pth,
                                                builder.field(builder.use("fi"), "type"),
                                                one_bt(
                                                    L,
                                                    builder.field(
                                                        L.get(
                                                            builder.field(builder.use("sb"), "type"), builder.use("k")
                                                        ),
                                                        "type",
                                                    ),
                                                ),
                                                L.cond(
                                                    L.eq(
                                                        L.len_(builder.use("srets")),
                                                        L.len_(builder.field(builder.use("sb"), "type")),
                                                    ),
                                                    L.some(
                                                        "expr",
                                                        builder.field(
                                                            L.get(builder.use("srets"), builder.use("k")), "e"
                                                        ),
                                                    ),
                                                    L.none("expr"),
                                                ),
                                            ),
                                        ),
                                    ),
                                )
                            ],
                        ),
                        ts(L, out, builder.field(builder.use("sb"), "sql")),
                    ),
                ),
            ),
            L.if_(
                L.not_(L.is_tag(g("source"), ["select"])),
                builder.let("inserting", L.new_list("str")),
                builder.let("column_infos", L.new_list("field_info")),
                builder.let("column_refs", L.new_list("field_ref")),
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
                                L.push(builder.use("column_refs"), builder.use("col")),
                                L.ifel(
                                    contains(L, builder.use("inserting"), lambda x: x, frkey(builder.use("col"))),
                                    [
                                        cerr(
                                            L,
                                            c,
                                            pth,
                                            "Duplicate field ",
                                            field_ref_debug(L, builder.use("col")),
                                            " in insert",
                                        )
                                    ],
                                    [L.push(builder.use("inserting"), frkey(builder.use("col")))],
                                ),
                            ),
                        ),
                    ),
                ),
                missing_check(c, pth, builder.use("inserting")),
                L.if_(
                    L.eq(L.len_(builder.use("column_infos")), L.len_(builder.use("columns"))),
                    ts(L, out, "("),
                    counted(
                        L,
                        "ci",
                        builder.use("column_infos"),
                        "fi",
                        comma(L, out, builder.use("ci")),
                        tid(L, out, builder.field(builder.use("fi"), "sql_name")),
                    ),
                    ts(L, out, ") values"),
                    counted(
                        L,
                        "rii",
                        builder.use("rows"),
                        "row",
                        builder.module_builder.labeled(
                            "rl",
                            builder.sequence(
                                comma(L, out, builder.use("rii")),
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
                                ts(L, out, "("),
                                L.range_(
                                    L.len_(builder.use("row")),
                                    "k",
                                    comma(L, out, builder.use("k")),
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
                                            field_ref_debug(L, L.get(builder.use("column_refs"), builder.use("k"))),
                                            ")",
                                        ),
                                    ),
                                    builder.let(
                                        "vb",
                                        build(L, c, builder.use("vpath"), builder.use("scope"), builder.use("val")),
                                    ),
                                    L.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            L.m(c, "errs"),
                                            builder.use("vpath"),
                                            builder.field(builder.use("fi"), "type"),
                                            builder.field(builder.use("vb"), "type"),
                                            L.some("expr", builder.use("val")),
                                        ),
                                    ),
                                    ts(L, out, builder.field(builder.use("vb"), "sql")),
                                ),
                                ts(L, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                g("on_conflict"),
                "oc",
                builder.sequence(),
                (
                    "some",
                    builder.match_of(
                        builder.use("oc"),
                        "set",
                        builder.sequence(),
                        (
                            "duplicate_key_update",
                            builder.sequence(
                                ts(L, out, "on duplicate key update"),
                                L.m(c, "set_in_duplicate_key_update", L.true()),
                                L.call(
                                    "set_build",
                                    builder.tuple(c, pth, builder.use("scope"), out, builder.use("set"), L.false()),
                                ),
                                L.m(c, "set_in_duplicate_key_update", L.false()),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("has_returning", L.lt(L.int_(0), L.len_(g("returning")))),
            L.if_(
                L.and_(builder.use("has_returning"), L.is_tag(rc, ["one"])),
                L.if_(
                    g("ignore"),
                    cerr(
                        L,
                        c,
                        pth,
                        "`insert ignore ... returning` returns no row when the insert is ignored, so the result must "
                        "be optional",
                    ),
                ),
                L.if_(
                    L.or_(L.lt(L.int_(1), L.len_(builder.use("rows"))), L.is_tag(g("source"), ["select"])),
                    cerr(L, c, pth, "This insert can return more than one row, so the result count can't be one"),
                ),
            ),
            L.if_(
                L.and_(
                    builder.use("has_returning"),
                    L.is_tag(rc, ["maybe_one"]),
                    L.lt(L.int_(1), L.len_(builder.use("rows"))),
                ),
                cerr(L, c, pth, "This insert returns more than one row, so the result count can't be at most one"),
            ),
            builder.let(
                "out_type",
                L.call("returning_build", builder.tuple(c, pth, builder.use("scope"), out, g("returning"), rc)),
            ),
            L.ret(built(L, builder.use("out_type"), text(L, out))),
        ]

    L.func("insert_build", ("tup", "insert", "qctx", ("list", "str"), "res_count"), "built", insert_build)

    def aliased(q, c):
        return [
            builder.let("info", lookup_table(L, c, L.g(q, "get_table"))),
            *table_scope(L.g(q, "get_alias")),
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
            builder.let(
                "joins", L.call("joins_build", builder.tuple(c, L.a(2), L.g(q, "get_join"), builder.use("scope")))
            ),
        ]

    def update_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
        out = builder.use("out")
        return [
            unknown_table(L, "update"),
            L.if_(
                L.not_(L.is_tag(rc, ["none"])),
                cerr(
                    L,
                    c,
                    pth,
                    "MariaDB doesn't support returning values from updates, but result count is ",
                    L.call("res_count_debug", rc),
                ),
            ),
            *aliased(q, c),
            builder.let("out", tok(L)),
            ts(L, out, "update"),
            tid(L, out, L.g(builder.use("info"), "sql_name")),
            builder.match_of(
                L.g(q, "get_alias"),
                "al",
                builder.sequence(),
                ("some", builder.sequence(ts(L, out, "as"), tid(L, out, builder.use("al")))),
            ),
            ts(L, out, builder.use("joins")),
            ts(L, out, "set"),
            builder.let("values", L.new_list("set_pair")),
            L.each(
                L.g(q, "get_values"),
                "uv",
                L.push(
                    builder.use("values"),
                    builder.match_of(
                        L.g(q, "get_alias"),
                        "al",
                        None,
                        ("none", builder.use("uv")),
                        (
                            "some",
                            L.cond(
                                L.eq(builder.field(builder.use("uv"), "field", "table_id"), L.g(q, "get_table")),
                                L.mk(
                                    "set_pair",
                                    entry(
                                        "field",
                                        L.mk(
                                            "field_ref",
                                            entry("field_id", builder.field(builder.use("uv"), "field", "field_id")),
                                            entry("table_id", builder.use("al")),
                                        ),
                                    ),
                                    entry("value", builder.field(builder.use("uv"), "value")),
                                ),
                                builder.use("uv"),
                            ),
                        ),
                    ),
                ),
            ),
            L.call("set_build", builder.tuple(c, pth, builder.use("scope"), out, builder.use("values"), L.true())),
            where_clause(L, out, c, pth, L.g(q, "get_where_"), builder.use("scope")),
            L.if_(
                L.and_(
                    L.lt(L.int_(0), L.len_(L.g(q, "get_join"))),
                    L.or_(L.lt(L.int_(0), L.len_(L.g(q, "get_order"))), L.is_some(L.g(q, "get_limit"))),
                ),
                cerr(L, c, pth, "MariaDB doesn't support `order by` or `limit` in updates with joins"),
            ),
            L.call(
                "order_limit_build",
                builder.tuple(c, pth, builder.use("scope"), out, L.g(q, "get_order"), L.g(q, "get_limit")),
            ),
            L.ret(built(L, L.new_list("bt"), text(L, out))),
        ]

    L.func("update_build", ("tup", "update", "qctx", ("list", "str"), "res_count"), "built", update_build)

    def delete_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
        out = builder.use("out")

        def g(f):
            return L.g(q, "get_" + f)

        return [
            unknown_table(L, "delete"),
            *aliased(q, c),
            builder.let("out", tok(L)),
            L.ifel(
                L.or_(L.is_some(g("alias")), L.lt(L.int_(0), L.len_(g("join"))), L.lt(L.int_(0), L.len_(g("targets")))),
                [
                    L.if_(
                        L.or_(
                            L.lt(L.int_(0), L.len_(g("order"))),
                            L.is_some(g("limit")),
                            L.lt(L.int_(0), L.len_(g("returning"))),
                        ),
                        cerr(
                            L,
                            c,
                            pth,
                            "MariaDB doesn't support `order by`, `limit` or `returning` in deletes with joins or a "
                            "table alias",
                        ),
                    ),
                    ts(L, out, "delete"),
                    L.ifel(
                        L.eq(L.len_(g("targets")), L.int_(0)),
                        [
                            tid(
                                L,
                                out,
                                L.match(
                                    g("alias"),
                                    "al",
                                    [("some", builder.use("al"))],
                                    L.g(builder.use("info"), "sql_name"),
                                ),
                            )
                        ],
                        [
                            counted(
                                L,
                                "ti",
                                g("targets"),
                                "tg",
                                comma(L, out, builder.use("ti")),
                                L.if_(
                                    L.and_(
                                        L.not_(builder.call_method(L.g(c, "table_aliases"), "has", builder.use("tg"))),
                                        L.not_(has_table(L, c, builder.use("tg"))),
                                    ),
                                    cerr(
                                        L,
                                        c,
                                        pth,
                                        "Delete target ",
                                        builder.use("tg"),
                                        " isn't a table or alias in the query",
                                    ),
                                ),
                                tid(L, out, builder.use("tg")),
                            )
                        ],
                    ),
                    ts(L, out, "from"),
                    tid(L, out, L.g(builder.use("info"), "sql_name")),
                    builder.match_of(
                        g("alias"),
                        "al",
                        builder.sequence(),
                        ("some", builder.sequence(ts(L, out, "as"), tid(L, out, builder.use("al")))),
                    ),
                    ts(L, out, builder.use("joins")),
                ],
                [ts(L, out, "delete from"), tid(L, out, L.g(builder.use("info"), "sql_name"))],
            ),
            where_clause(L, out, c, pth, g("where_"), builder.use("scope")),
            L.call("order_limit_build", builder.tuple(c, pth, builder.use("scope"), out, g("order"), g("limit"))),
            builder.let(
                "out_type",
                L.call("returning_build", builder.tuple(c, pth, builder.use("scope"), out, g("returning"), rc)),
            ),
            L.ret(built(L, builder.use("out_type"), text(L, out))),
        ]

    L.func("delete_build", ("tup", "delete", "qctx", ("list", "str"), "res_count"), "built", delete_build)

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


def declare_builders(L):
    builder = L.builder

    def add_order(obj):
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

    for obj in ["select", "select_body"]:
        add_returns(L, obj)
        add_order(obj)
        setter(L, obj, "where_", "where_", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "group", "group", ("list", "expr"))
        setter(L, obj, "having", "having", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "limit", "limit", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "offset", "offset", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "distinct", "distinct", "bool")
        pusher(L, obj, "join", "join", "join")
        pusher(L, obj, "junction", "junctions", "junction")
    setter(L, "select", "with", "with", "with", lambda x: L.some("with", x))
    setter(L, "select", "fetch", "fetch", "select_fetch", lambda x: L.some("select_fetch", x))
    setter(L, "select", "first", "first", "select", lambda x: L.some("select", x))
    setter(L, "select", "lock", "lock", "select_lock", lambda x: L.some("select_lock", x))
    L.method(
        "select",
        "window",
        ("tup", "str", "window_spec"),
        None,
        lambda: [L.push(L.inner("windows"), L.mk("named_window", entry("name", L.a(0)), entry("spec", L.a(1))))],
    )
    for obj in ["insert", "delete"]:
        add_returns(L, obj)
    setter(L, "insert", "ignore", "ignore", "()", lambda x: L.true())
    setter(
        L,
        "insert",
        "replace",
        "on_conflict",
        "()",
        lambda x: L.some("insert_conflict", L.var("insert_conflict", "replace")),
    )

    setter(
        L,
        "insert",
        "on_duplicate_key_update",
        "on_conflict",
        ("list", ("tup", "field", "expr")),
        lambda x: L.some("insert_conflict", L.var("insert_conflict", "duplicate_key_update", set_pairs(L, x))),
    )
    setter(L, "insert", "on_conflict", "on_conflict", "insert_conflict", lambda x: L.some("insert_conflict", x))
    setter(L, "insert", "source", "source", "insert_source")
    for obj in ["update", "delete"]:
        add_order(obj)
        setter(L, obj, "where_", "where_", "expr", lambda x: L.some("expr", x))
        setter(L, obj, "alias", "alias", "str", lambda x: L.some("str", x))
        setter(L, obj, "limit", "limit", "expr", lambda x: L.some("expr", x))
        pusher(L, obj, "join", "join", "join")
    pusher(L, "delete", "target", "targets", "str")

    def table_source(t):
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
            *dup_check(L, "insert", "id"),
            L.ret(
                L.new(
                    "insert",
                    entry("ignore", L.false()),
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
            *dup_check(L, "update", "id"),
            L.ret(
                L.new(
                    "update",
                    entry("alias", L.none("str")),
                    entry("join", L.new_list("join")),
                    entry("limit", L.none("expr")),
                    entry("order", L.new_list("order_by")),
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
                    entry("join", L.new_list("join")),
                    entry("limit", L.none("expr")),
                    entry("order", L.new_list("order_by")),
                    entry("returning", L.new_list("returning")),
                    entry("table", L.g(builder.use("arg"), "id")),
                    entry("targets", L.new_list("str")),
                    entry("where_", L.none("expr")),
                )
            )
        ],
    )

    def query(kind, name, rc, res_name):
        return L.mk(
            "query",
            entry("name", name),
            entry("body", L.var("query_body", kind, L.a(0))),
            entry("res_count", rc),
            entry("res_name", res_name),
        )

    for kind in ["delete", "insert", "select", "select_body", "update"]:
        L.func(
            "body_" + kind, kind, "query_body", lambda kind=kind: [L.ret(L.var("query_body", kind, builder.use("arg")))]
        )
        if kind in ("select_body", "update"):
            continue
        L.func(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [L.ret(query(kind, L.a(1), L.a(2), L.none("str")))],
        )
        L.func(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [L.ret(query(kind, L.a(1), L.a(2), L.some("str", L.a(3))))],
        )
    # an update returns nothing: its result count is always None
    L.func(
        "update_build_query",
        ("tup", "update", "str"),
        "query",
        lambda: [L.ret(query("update", L.a(1), L.var("res_count", "none"), L.none("str")))],
    )

    # sources, joins, junctions, ctes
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
    L.func(
        "join_source_subsel",
        "select",
        "join_source",
        lambda: [L.ret(L.var("join_source", "subsel", builder.use("arg")))],
    )
    # `(param, types, with_ordinality, columns)`
    L.func(
        "join_source_unnest",
        ("tup", "str", ("list", "type"), "bool", ("list", "str")),
        "join_source",
        lambda: [
            L.ret(
                L.var(
                    "join_source",
                    "unnest",
                    L.mk(
                        "unnest_source",
                        entry("param", L.a(0)),
                        entry("types", L.a(1)),
                        entry("with_ordinality", L.a(2)),
                        entry("columns", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "join_condition")),
        "join",
        lambda: [L.ret(L.mk("join", entry("condition", L.a(2)), entry("source", L.a(1)), entry("type", L.a(0))))],
    )
    L.func("join_condition_natural", "()", "join_condition", lambda: [L.ret(L.var("join_condition", "natural"))])
    L.func(
        "join_condition_on",
        "expr",
        "join_condition",
        lambda: [L.ret(L.var("join_condition", "on", builder.use("arg")))],
    )
    L.func(
        "join_condition_using",
        ("list", "str"),
        "join_condition",
        lambda: [L.ret(L.var("join_condition", "using", builder.use("arg")))],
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
                    "cte", entry("body", L.a(1)), entry("columns", L.new_list("cte_column")), entry("table_id", L.a(0))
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
    L.func("returning", ("tup", "expr", ("opt", "str")), "returning", lambda: [L.ret(returning(L, L.a(0), L.a(1)))])
    L.func(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [L.ret(L.mk("select_fetch", entry("quantity", L.a(0)), entry("with_ties", L.a(1))))],
    )


# ---- generate: queries against a version


def declare_generate(L):
    builder, mb = L.builder, L.module_builder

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
                    builder.let("ft", L.g(builder.use("f"), "type")),
                    L.push(
                        builder.use("fis"),
                        L.mk(
                            "field_info",
                            entry("field_id", L.g(builder.use("f"), "id")),
                            entry(
                                "has_default",
                                L.or_(
                                    builder.field(builder.use("ft"), "auto_increment"),
                                    L.is_some(builder.field(builder.use("ft"), "default")),
                                ),
                            ),
                            entry("sql_name", L.g(builder.use("f"), "id")),
                            entry("type", builder.field(builder.use("ft"), "type")),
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

    def b2i(x):
        return mb.as_(x, mb.types_int())

    # the SQL split at the markers (`\x01<i>\x01`, `\x01L<i>\x01`, `\x01T<i>\x01`), each marker replaced by its
    # argument (generate's `split(PARAM_MARKER)`)
    L.func(
        "sql_parts",
        ("tup", "str", ("list", "query_arg")),
        ("list", "query_part"),
        lambda: [
            builder.let("parts", L.new_list("query_part")),
            L.cell("cur", builder.list_new(mb.types_byte())),
            L.cell("odd", L.false()),
            L.each(
                builder.call(mb.eval_str_utf8(), L.a(0)),
                "x",
                L.ifel(
                    L.eq(b2i(builder.use("x")), L.int_(1)),
                    [
                        L.ifel(
                            L.cv("odd"),
                            [
                                builder.let("digits", L.cv("cur")),
                                builder.let(
                                    "start",
                                    L.cond(
                                        L.or_(
                                            L.eq(b2i(L.get(builder.use("digits"), L.int_(0))), L.int_(ord("L"))),
                                            L.eq(b2i(L.get(builder.use("digits"), L.int_(0))), L.int_(ord("T"))),
                                        ),
                                        L.int_(1),
                                        L.int_(0),
                                    ),
                                ),
                                L.cell("n", L.int_(0)),
                                L.range_(
                                    L.len_(builder.use("digits")),
                                    "k",
                                    L.if_(
                                        L.not_(L.lt(builder.use("k"), builder.use("start"))),
                                        L.cset(
                                            "n",
                                            L.add(
                                                mb.operator_mul(L.cv("n"), L.int_(10)),
                                                L.sub(
                                                    b2i(L.get(builder.use("digits"), builder.use("k"))),
                                                    L.int_(ord("0")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                L.push(builder.use("parts"), L.var("query_part", "arg", L.get(L.a(1), L.cv("n")))),
                            ],
                            [L.push(builder.use("parts"), L.var("query_part", "text", L.call("utf8", L.cv("cur"))))],
                        ),
                        L.cset("odd", L.not_(L.cv("odd"))),
                        L.cset("cur", builder.list_new(mb.types_byte())),
                    ],
                    [L.push(L.cv("cur"), builder.use("x"))],
                ),
            ),
            L.push(builder.use("parts"), L.var("query_part", "text", L.call("utf8", L.cv("cur")))),
            L.ret(builder.use("parts")),
        ],
    )

    def build_query():
        q = L.a(1)
        return [
            *query_head(L, q),
            builder.let("errs2", L.m(builder.use("qc"), "errs")),
            builder.let("returns", L.new_list("column")),
            builder.let(
                "single",
                L.and_(
                    L.eq(L.len_(builder.field(builder.use("res"), "type")), L.int_(1)),
                    L.not_(L.is_some(builder.field(q, "res_name"))),
                ),
            ),
            counted(
                L,
                "ri",
                builder.field(builder.use("res"), "type"),
                "rt",
                builder.module_builder.labeled(
                    "rl",
                    builder.sequence(
                        *column_checks(L, "errs2"),
                    ),
                ),
            ),
            query_errs(L, "errs2"),
            L.ret(
                L.var(
                    "query_res",
                    "ok",
                    L.mk(
                        "query_out",
                        entry("name", builder.field(q, "name")),
                        entry(
                            "parts",
                            L.call(
                                "sql_parts",
                                builder.tuple(
                                    builder.field(builder.use("res"), "sql"), L.g(builder.use("qc"), "query_args")
                                ),
                            ),
                        ),
                        entry("args", L.g(builder.use("qc"), "args")),
                        entry("returns", builder.use("returns")),
                        entry("res_count", builder.field(q, "res_count")),
                        entry("res_name", builder.field(q, "res_name")),
                    ),
                )
            ),
        ]

    L.func("build_query", ("tup", "version", "query"), "query_res", build_query)
    # the statement's text against the version, errors dropped (`build_migration`)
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


def exports(L):
    builder = L.builder

    def f(name):
        return builder.field(builder.use("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, f(prefix + "_" + tag)) for tag in tags])

    return builder.record(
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
        entry(
            "table",
            builder.record(
                entry("type", t("table")),
                entry("field", f("table_field")),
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
            builder.record(
                entry("type", t("constraint")),
                entry("renamed_from", f("constraint_renamed_from")),
                entry("on_delete", f("constraint_on_delete")),
                entry("on_update", f("constraint_on_update")),
            ),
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
                entry("simple", f("type_simple_of")),
                entry("simple_type", t("type_simple")),
                *[entry(n, f("type_" + n)) for n in TYPE_FNS],
            ),
        ),
        entry("prims", builder.record(*[entry(tag, f("prim_" + tag)) for tag in PRIMS])),
        entry(
            "fields",
            builder.record(
                entry("type", t("field_type")),
                entry("variant_type", t("type_variant")),
                entry("opt", f("field_opt")),
                entry("auto_increment", f("field_auto_increment")),
                entry("default", f("field_default")),
                entry("max_len", f("field_max_len")),
                entry("precision", f("field_precision")),
                entry("scale", f("field_scale")),
                *[entry(n, f("field_" + n)) for n in FIELD_FNS],
            ),
        ),
        entry(
            "fk_action",
            builder.record(
                entry("type", t("fk_action")), *[entry(tag, f("fk_action_" + tag)) for tag, _, _ in FK_ACTIONS]
            ),
        ),
        entry("expr", builder.record(*mariadb_expr.export_pairs(L))),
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
                entry("fetch_type", t("select_fetch")),
                entry("lock", group("select_lock", [tag for tag, _ in LOCKS])),
            ),
        ),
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
                    *([] if kind == "update" else [entry("build_query_named_res", f(kind + "_build_query_named_res"))]),
                    entry("build_migration", f(kind + "_build_migration")),
                    entry("body", f("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
        entry(
            "insert_conflict",
            builder.record(entry("type", t("insert_conflict")), entry("replace", f("insert_conflict_replace"))),
        ),
        entry(
            "insert_source",
            builder.record(entry("rows", f("insert_source_rows")), entry("select", f("insert_source_select"))),
        ),
        entry("join_type", group("join_type", JOIN_TYPES)),
        entry(
            "join_condition",
            builder.record(
                entry("type", t("join_condition")),
                entry("natural", f("join_condition_natural")),
                entry("on", f("join_condition_on")),
                entry("using", f("join_condition_using")),
            ),
        ),
        entry(
            "source",
            builder.record(
                entry("named", f("named_source")),
                entry("empty", f("join_source_empty")),
                entry("table", f("join_source_table")),
                entry("table_id", f("join_source_table_id")),
                entry("subsel", f("join_source_subsel")),
                entry("unnest", f("join_source_unnest")),
                entry("join", f("join")),
                entry("join_type", t("join")),
                entry("named_type", t("named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(entry("new", f("junction")), *[entry(tag, f("junction_op_" + tag)) for tag, _ in JUNCTIONS]),
        ),
        entry("cte", builder.record(entry("type", t("cte")), entry("new", f("cte_new")))),
        entry("with", f("with_new")),
        entry("returning", f("returning")),
        entry("migrate", f("migrate")),
        entry("build_query", f("build_query")),
        entry("type_debug", f("type_debug")),
        entry("order_type", t("order")),
        entry("window_spec_type", t("window_spec")),
        entry(
            "query_res",
            builder.record(
                entry("type", t("query_res")), entry("part_type", t("query_part")), entry("arg_type", t("query_arg"))
            ),
        ),
        entry("migration_res", builder.record(entry("type", t("migration_res")))),
    )


def declare_constructors(L):
    """Nullary constructors of the enums the exports name (`prim_<tag>`, `fk_action_<tag>`)."""
    for tag in PRIMS:
        L.func("prim_" + tag, "()", "type_prim", lambda tag=tag: [L.ret(L.var("type_prim", tag))])
    for tag, _, _ in FK_ACTIONS:
        L.func("fk_action_" + tag, "()", "fk_action", lambda tag=tag: [L.ret(L.var("fk_action", tag))])
