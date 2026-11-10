"""good-ormning-mariadb.atz, query part: the statements of `mariadb/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`mariadb/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL (text pieces between the parameter markers' arguments), the parameters (the
crate's `rust_args`) and the result columns."""

from functools import partial

from ..eco_mb import p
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
    e, mb = L.e, L.mb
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
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(d)) for t, d in RES_COUNTS]))],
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
        mariadb_expr.quoted(L, L.e.fld(f, "field_id")),
        ", table_id: ",
        mariadb_expr.quoted(L, L.e.fld(f, "table_id")),
        " }",
    )


def mk_binding(L, id_, table_id):
    return L.mk("binding", p("id", id_), p("table_id", table_id))


def bkey(L, b):
    return L.cat(L.e.fld(b, "table_id"), SEP, L.e.fld(b, "id"))


def build(L, c, pth, sc, x):
    return L.call("expr_build", L.e.tup(c, pth, sc, x))


def has_table(L, c, k):
    return L.e.call_m(L.g(c, "tables"), "has", k)


def lookup_table(L, c, k):
    return L.e.call_m(L.g(c, "tables"), "get", k)


def put(L, sc, b, t):
    return L.call("scope_put", L.e.tup(sc, b, t))


def first_where(L, list_, name, cond, value, spec):
    """The option of `value` for the first element `name` of `list_` where `cond` holds."""
    e = L.e
    lbl = L.label("fw")
    return e.mb.labeled(
        lbl,
        e.seq(
            L.each(list_, name, L.if_(cond, e.mb.return_to(lbl, L.some(spec, value)))),
            e.mb.return_to(lbl, L.none(spec)),
        ),
    )


def counted(L, name, list_, var, *stmts):
    """`for (name, var) in list_.enumerate()`: `name` is the index."""
    e = L.e
    return e.seq(
        L.cell(name + "_i", L.int_(0)),
        L.each(
            list_,
            var,
            e.let(name, L.cv(name + "_i")),
            L.cset(name + "_i", L.add(L.cv(name + "_i"), L.int_(1))),
            *stmts,
        ),
    )


def comma(L, out, i):
    return L.if_(L.lt(L.int_(0), i), ts(L, out, ","))


def order_clause(L, out, c, pth, orders, scope):
    e = L.e
    return L.if_(
        L.lt(L.int_(0), L.len_(orders)),
        ts(L, out, "order by"),
        counted(
            L,
            "oi",
            orders,
            "ob",
            e.let("opath", pp(L, pth, "Order by clause ", L.to_s(e.v("oi")))),
            comma(L, out, e.v("oi")),
            e.let("obb", build(L, c, e.v("opath"), scope, e.fld(e.v("ob"), "expr"))),
            ts(L, out, e.fld(e.v("obb"), "sql")),
            ts(L, out, L.call("order_sql", e.fld(e.v("ob"), "order"))),
        ),
    )


def group_scope(L, scope, out_type):
    """`scope` plus the outputs (by their local name) whose name no scope key has."""
    e = L.e
    return [
        e.let("group_scope", L.call("scope_clone", scope)),
        L.each(
            out_type,
            "gt",
            L.if_(
                L.and_(
                    L.not_(L.eq(e.fld(e.v("gt"), "binding", "id"), L.s(""))),
                    L.not_(
                        contains(
                            L,
                            L.g(scope, "entries"),
                            lambda x: e.fld(x, "binding", "id"),
                            e.fld(e.v("gt"), "binding", "id"),
                        )
                    ),
                ),
                put(
                    L,
                    e.v("group_scope"),
                    mk_binding(L, e.fld(e.v("gt"), "binding", "id"), L.s("")),
                    e.fld(e.v("gt"), "type"),
                ),
            ),
        ),
    ]


def group_having(L, out, c, pth, group, having):
    e = L.e
    return e.seq(
        L.if_(
            L.lt(L.int_(0), L.len_(group)),
            ts(L, out, "group by"),
            counted(
                L,
                "gi",
                group,
                "gx",
                e.let("gpath", pp(L, pth, "Group by clause ", L.to_s(e.v("gi")))),
                comma(L, out, e.v("gi")),
                e.let("gb", build(L, c, e.v("gpath"), e.v("group_scope"), e.v("gx"))),
                ts(L, out, e.fld(e.v("gb"), "sql")),
            ),
        ),
        e.match_of(
            having,
            "hv",
            e.seq(),
            (
                "some",
                e.seq(
                    ts(L, out, "having"),
                    e.let("hpath", pp(L, pth, "Having")),
                    e.let("hb", build(L, c, e.v("hpath"), e.v("group_scope"), e.v("hv"))),
                    L.call("check_bool", e.tup(c, e.v("hpath"), e.fld(e.v("hb"), "type"))),
                    ts(L, out, e.fld(e.v("hb"), "sql")),
                ),
            ),
        ),
    )


def junctions_clause(L, out, c, pth, junctions):
    """The junctions, each checked against (and refining) the cell `ot`."""
    e = L.e
    return counted(
        L,
        "jni",
        junctions,
        "jn",
        e.let("jnpath", pp(L, pth, "Junction ", L.to_s(e.v("jni")))),
        ts(L, out, L.match(e.fld(e.v("jn"), "op"), "_", [(t, L.s(s)) for t, s in JUNCTIONS])),
        e.let(
            "jnb",
            L.call("query_body_build", e.tup(e.fld(e.v("jn"), "body"), c, e.v("jnpath"), L.var("res_count", "many"))),
        ),
        L.cset("ot", L.call("check_general_same", e.tup(c, e.v("jnpath"), L.cv("ot"), e.fld(e.v("jnb"), "type")))),
        ts(L, out, "("),
        ts(L, out, e.fld(e.v("jnb"), "sql")),
        ts(L, out, ")"),
    )


# ---- utils.rs


def declare_clauses(L):
    e = L.e
    c, pth = L.a(0), L.a(1)

    def returning_values():
        c, pth, scope, out, outputs, rc = [L.a(i) for i in range(6)]
        return [
            e.let("fields", L.new_list("bt")),
            counted(
                L,
                "ri",
                outputs,
                "r",
                e.mb.labeled(
                    "ro",
                    e.seq(
                        comma(L, out, e.v("ri")),
                        e.let("rpath", pp(L, pth, "Returning ", L.to_s(e.v("ri")))),
                        *returning_one(
                            L,
                            c,
                            scope,
                            out,
                            lambda: L.m(c, "errs"),
                            lambda: mk_binding(L, e.fld(e.v("fv"), "field_id"), e.fld(e.v("fv"), "table_id")),
                        ),
                    ),
                ),
            ),
            returning_count_check(L, rc, partial(cerr, L, c, pth)),
            L.ret(e.v("fields")),
        ]

    rv_args = ("tup", "qctx", ("list", "str"), "scope", "tokens", ("list", "returning"), "res_count")
    L.func("returning_values_build", rv_args, ("list", "bt"), returning_values)
    L.func(
        "returning_build",
        rv_args,
        ("list", "bt"),
        lambda: [
            L.if_(L.lt(L.int_(0), L.len_(L.a(4))), ts(L, L.a(3), "returning")),
            L.ret(L.call("returning_values_build", e.tup(*[L.a(i) for i in range(6)]))),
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
                    L.eq(e.fld(L.a(2), "table_id"), L.a(0)),
                    L.call("table_info_field", e.tup(L.a(1), e.fld(L.a(2), "field_id"))),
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
                e.mb.labeled(
                    "sl",
                    e.seq(
                        e.let("spath", pp(L, pth, "Set field ", L.to_s(e.v("si")))),
                        comma(L, out, e.v("si")),
                        e.let("sf", e.fld(e.v("sp"), "field")),
                        e.let("alias_some", e.call_m(L.g(c, "table_aliases"), "has", e.fld(e.v("sf"), "table_id"))),
                        e.let(
                            "tref",
                            L.cond(
                                e.v("alias_some"),
                                e.call_m(L.g(c, "table_aliases"), "get", e.fld(e.v("sf"), "table_id")),
                                e.fld(e.v("sf"), "table_id"),
                            ),
                        ),
                        L.if_(
                            L.not_(has_table(L, c, e.v("tref"))),
                            cerr(
                                L,
                                c,
                                e.v("spath"),
                                "Set field ",
                                field_ref_debug(L, e.v("sf")),
                                " is in an unknown table",
                            ),
                            e.mb.return_label("sl"),
                        ),
                        e.let("tinfo", lookup_table(L, c, e.v("tref"))),
                        e.match_of(
                            L.call("table_info_field", e.tup(e.v("tinfo"), e.fld(e.v("sf"), "field_id"))),
                            "fi",
                            None,
                            (
                                "none",
                                cerr(L, c, e.v("spath"), "Set field ", field_ref_debug(L, e.v("sf")), " is not known"),
                            ),
                            (
                                "some",
                                e.seq(
                                    L.if_(
                                        qualify,
                                        L.ifel(
                                            e.v("alias_some"),
                                            [tid(L, out, e.fld(e.v("sf"), "table_id"))],
                                            [tid(L, out, L.g(e.v("tinfo"), "sql_name"))],
                                        ),
                                        ts(L, out, "."),
                                    ),
                                    tid(L, out, e.fld(e.v("fi"), "sql_name")),
                                    ts(L, out, "="),
                                    e.let("vb", build(L, c, e.v("spath"), scope, e.fld(e.v("sp"), "value"))),
                                    L.call(
                                        "check_assignable_expr",
                                        e.tup(
                                            L.m(c, "errs"),
                                            e.v("spath"),
                                            e.fld(e.v("fi"), "type"),
                                            e.fld(e.v("vb"), "type"),
                                            L.some("expr", e.fld(e.v("sp"), "value")),
                                        ),
                                    ),
                                    ts(L, out, e.fld(e.v("vb"), "sql")),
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
            e.match_of(
                limit,
                "lim",
                e.seq(),
                (
                    "some",
                    e.seq(
                        L.call("check_limit_arg", e.tup(c, pth, e.v("lim"))),
                        ts(L, out, "limit"),
                        e.let("lpath", pp(L, pth, "Limit")),
                        e.let("lb", build(L, c, e.v("lpath"), scope, e.v("lim"))),
                        L.call("check_limit_type", e.tup(c, e.v("lpath"), e.fld(e.v("lb"), "type"))),
                        ts(L, out, e.fld(e.v("lb"), "sql")),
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
            p("field_id", e.fld(col, "field_id")),
            p("has_default", L.false()),
            p("sql_name", e.fld(col, "sql_name")),
            p("type", t),
        )

    def got_type(b, k):
        return e.fld(L.get(e.fld(b, "type"), k), "type")

    def with_build():
        w = L.a(2)
        return [
            e.let("out", tok(L)),
            ts(L, e.v("out"), "with"),
            L.if_(e.fld(w, "recursive"), ts(L, e.v("out"), "recursive")),
            counted(
                L,
                "ci",
                e.fld(w, "ctes"),
                "cte",
                comma(L, e.v("out"), e.v("ci")),
                e.let("cpath", pp(L, pth, "CTE ", L.to_s(e.v("ci")))),
                e.let("cols", L.g(e.v("cte"), "columns")),
                e.let("ctid", L.g(e.v("cte"), "table_id")),
                tid(L, e.v("out"), e.v("ctid")),
                ts(L, e.v("out"), "("),
                counted(
                    L,
                    "coli",
                    e.v("cols"),
                    "col",
                    comma(L, e.v("out"), e.v("coli")),
                    tid(L, e.v("out"), e.fld(e.v("col"), "sql_name")),
                ),
                ts(L, e.v("out"), ")"),
                ts(L, e.v("out"), "as"),
                ts(L, e.v("out"), "("),
                L.if_(
                    e.fld(w, "recursive"),
                    e.let("real_errs", L.m(c, "errs")),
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
                            ("some", L.push(e.v("rfields"), cte_field(e.v("col"), e.v("want")))),
                            (
                                "none",
                                L.if_(
                                    L.lt(e.v("k"), L.len_(e.fld(e.v("first"), "type"))),
                                    L.push(e.v("rfields"), cte_field(e.v("col"), got_type(e.v("first"), e.v("k")))),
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
                                                "check_assignable_expr",
                                                e.tup(
                                                    L.m(c, "errs"),
                                                    pp(L, e.v("cpath"), "Select return ", L.to_s(e.v("k"))),
                                                    e.v("want"),
                                                    one_bt(L, got_type(e.v("bb"), e.v("k"))),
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
                                        L.some("type", got_type(e.v("bb"), e.v("k"))),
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
                        ("some", L.push(e.v("fields"), cte_field(e.v("col"), e.v("ct2")))),
                    ),
                ),
                e.call_m(
                    L.g(c, "tables"),
                    "put",
                    e.tup(e.v("ctid"), L.new("table_info", p("sql_name", e.v("ctid")), p("fields", e.v("fields")))),
                ),
                ts(L, e.v("out"), e.fld(e.v("bb"), "sql")),
                ts(L, e.v("out"), ")"),
            ),
            L.ret(text(L, e.v("out"))),
        ]

    L.func("with_build", ("tup", "qctx", ("list", "str"), "with"), "str", with_build)

    # every scope entry made optional (a right join)
    L.func(
        "scope_opt_all",
        "scope",
        None,
        lambda: [
            e.let("ents", L.g(e.v("arg"), "entries")),
            L.range_(
                L.len_(e.v("ents")),
                "k",
                e.let("ent", L.get(e.v("ents"), e.v("k"))),
                L.lset(
                    e.v("ents"),
                    e.v("k"),
                    L.mk(
                        "bt",
                        p("binding", e.fld(e.v("ent"), "binding")),
                        p("type", mariadb_expr.with_opt(L, e.fld(e.v("ent"), "type"), L.true())),
                    ),
                ),
            ),
        ],
    )


# ---- select.rs, select_body.rs


def declare_select(L):
    e = L.e

    def opt_bt(x):
        return L.mk(
            "bt", p("binding", e.fld(x, "binding")), p("type", mariadb_expr.with_opt(L, e.fld(x, "type"), L.true()))
        )

    def build_joins():
        c, pth, joins, scope = L.a(0), L.a(1), L.a(2), L.a(3)
        cond = e.fld(e.v("je"), "condition")
        jtype = e.fld(e.v("je"), "type")
        src_types = e.fld(e.v("src"), "type")

        def visible_left(name):
            """The first scope key named `name` of a table, not hidden."""
            return first_where(
                L,
                L.g(scope, "entries"),
                "lk",
                L.and_(
                    L.eq(e.fld(e.v("lk"), "binding", "id"), name),
                    L.not_(L.eq(e.fld(e.v("lk"), "binding", "table_id"), L.s(""))),
                    L.not_(contains(L, e.v("hidden"), lambda x: x, bkey(L, e.fld(e.v("lk"), "binding")))),
                ),
                e.fld(e.v("lk"), "binding"),
                "binding",
            )

        def merged(col, left, right):
            return L.push(e.v("merged"), L.mk("merged_col", p("col", col), p("left", left), p("right", right)))

        return [
            e.let("out", tok(L)),
            e.let("hidden", L.new_list("str")),
            counted(
                L,
                "ji",
                joins,
                "je",
                e.let("jpath", pp(L, pth, "Join ", L.to_s(e.v("ji")))),
                e.let("natural", L.match(cond, "jc", [("some", L.is_tag(e.v("jc"), ["natural"]))], L.false())),
                L.if_(
                    L.is_tag(jtype, ["comma"]),
                    L.each(L.g(scope, "entries"), "hk", L.push(e.v("hidden"), bkey(L, e.fld(e.v("hk"), "binding")))),
                ),
                L.if_(
                    e.v("natural"),
                    L.if_(
                        L.is_tag(jtype, ["comma", "cross"]),
                        cerr(L, c, e.v("jpath"), "Natural joins can't be comma or cross joins"),
                    ),
                    ts(L, e.v("out"), "natural"),
                ),
                ts(
                    L,
                    e.v("out"),
                    L.match(
                        jtype,
                        "_",
                        [
                            ("comma", L.s(",")),
                            ("inner", L.cond(e.v("natural"), L.s("join"), L.s("inner join"))),
                            ("left", L.s("left join")),
                            ("right", L.s("right join")),
                            ("cross", L.s("cross join")),
                        ],
                    ),
                ),
                L.if_(
                    L.and_(L.is_tag(jtype, ["left", "right"]), L.not_(L.is_some(cond))),
                    cerr(L, c, e.v("jpath"), "MariaDB requires `on` or `using` for left and right joins"),
                ),
                e.let("src", L.call("named_source_build", e.tup(c, e.v("jpath"), e.fld(e.v("je"), "source")))),
                ts(L, e.v("out"), e.fld(e.v("src"), "sql")),
                e.let("merged", L.new_list("merged_col")),
                e.match_of(
                    cond,
                    "jc",
                    e.seq(),
                    (
                        "some",
                        e.match_of(
                            e.v("jc"),
                            "jcv",
                            e.seq(),
                            (
                                "using",
                                L.each(
                                    e.v("jcv"),
                                    "col",
                                    e.let("left", visible_left(e.v("col"))),
                                    e.let(
                                        "right",
                                        first_where(
                                            L,
                                            src_types,
                                            "rk",
                                            L.eq(e.fld(e.v("rk"), "binding", "id"), e.v("col")),
                                            e.fld(e.v("rk"), "binding"),
                                            "binding",
                                        ),
                                    ),
                                    e.match_of(
                                        e.v("left"),
                                        "lb",
                                        None,
                                        (
                                            "none",
                                            cerr(
                                                L,
                                                c,
                                                e.v("jpath"),
                                                "Join `using` column ",
                                                e.v("col"),
                                                " isn't in any table on the left",
                                            ),
                                        ),
                                        (
                                            "some",
                                            e.match_of(
                                                e.v("right"),
                                                "rb",
                                                None,
                                                (
                                                    "none",
                                                    cerr(
                                                        L,
                                                        c,
                                                        e.v("jpath"),
                                                        "Join `using` column ",
                                                        e.v("col"),
                                                        " isn't in the joined table",
                                                    ),
                                                ),
                                                ("some", merged(e.v("col"), e.v("lb"), e.v("rb"))),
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
                                    e.match_of(
                                        visible_left(e.fld(e.v("nr"), "binding", "id")),
                                        "lb",
                                        None,
                                        ("none", e.seq()),
                                        (
                                            "some",
                                            merged(
                                                e.fld(e.v("nr"), "binding", "id"),
                                                e.v("lb"),
                                                e.fld(e.v("nr"), "binding"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.match_of(
                    jtype,
                    "_",
                    None,
                    *[
                        (
                            t,
                            L.each(
                                src_types, "nf", put(L, scope, e.fld(e.v("nf"), "binding"), e.fld(e.v("nf"), "type"))
                            ),
                        )
                        for t in ["comma", "inner", "cross"]
                    ],
                    (
                        "left",
                        L.each(
                            src_types,
                            "nf",
                            put(L, scope, e.fld(e.v("nf"), "binding"), e.fld(opt_bt(e.v("nf")), "type")),
                        ),
                    ),
                    (
                        "right",
                        e.seq(
                            L.call("scope_opt_all", scope),
                            L.each(
                                src_types, "nf", put(L, scope, e.fld(e.v("nf"), "binding"), e.fld(e.v("nf"), "type"))
                            ),
                        ),
                    ),
                ),
                L.each(
                    e.v("merged"),
                    "mc",
                    e.match_of(
                        L.call(
                            "scope_get",
                            e.tup(
                                scope,
                                L.cond(L.is_tag(jtype, ["right"]), e.fld(e.v("mc"), "right"), e.fld(e.v("mc"), "left")),
                            ),
                        ),
                        "mt",
                        None,
                        ("none", e.seq()),
                        ("some", put(L, scope, mk_binding(L, e.fld(e.v("mc"), "col"), L.s("")), e.v("mt"))),
                    ),
                ),
                e.match_of(
                    cond,
                    "jc",
                    e.seq(),
                    (
                        "some",
                        e.match_of(
                            e.v("jc"),
                            "jcv",
                            e.seq(),
                            (
                                "on",
                                e.seq(
                                    ts(L, e.v("out"), "on"),
                                    e.let("on_scope", L.call("scope_new")),
                                    L.each(
                                        L.g(scope, "entries"),
                                        "ok",
                                        L.if_(
                                            L.not_(
                                                contains(
                                                    L, e.v("hidden"), lambda x: x, bkey(L, e.fld(e.v("ok"), "binding"))
                                                )
                                            ),
                                            put(
                                                L,
                                                e.v("on_scope"),
                                                e.fld(e.v("ok"), "binding"),
                                                e.fld(e.v("ok"), "type"),
                                            ),
                                        ),
                                    ),
                                    e.let("onb", build(L, c, pp(L, e.v("jpath"), "On"), e.v("on_scope"), e.v("jcv"))),
                                    L.call("check_bool", e.tup(c, e.v("jpath"), e.fld(e.v("onb"), "type"))),
                                    ts(L, e.v("out"), e.fld(e.v("onb"), "sql")),
                                ),
                            ),
                            (
                                "using",
                                e.seq(
                                    ts(L, e.v("out"), "using ("),
                                    counted(
                                        L,
                                        "ui",
                                        e.v("jcv"),
                                        "uc",
                                        comma(L, e.v("out"), e.v("ui")),
                                        tid(L, e.v("out"), e.v("uc")),
                                    ),
                                    ts(L, e.v("out"), ")"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(text(L, e.v("out"))),
        ]

    L.func("joins_build", ("tup", "qctx", ("list", "str"), ("list", "join"), "scope"), "str", build_joins)

    def unnest_case():
        c, pth = L.a(0), L.a(1)
        u = e.v("js")
        return L.val(
            e.let("upath", pp(L, pth, "Unnest (", e.fld(u, "param"), ")")),
            e.match_of(
                e.fld(L.a(2), "alias"),
                "ual",
                None,
                (
                    "none",
                    e.seq(
                        cerr(L, c, e.v("upath"), "MariaDB requires derived tables to have an alias"),
                        L.ret(empty_built(L)),
                    ),
                ),
                ("some", e.seq()),
            ),
            e.let("ualias", L.unwrap(e.fld(L.a(2), "alias"), "unnest alias")),
            L.if_(
                L.not_(L.call("list_param_values", e.tup(c, e.v("upath"), e.fld(u, "param"), e.fld(u, "types")))),
                L.ret(empty_built(L)),
            ),
            e.let("utypes", L.new_list("type")),
            L.each(e.fld(u, "types"), "ut", L.push(e.v("utypes"), e.v("ut"))),
            e.let("names", L.new_list("str")),
            L.ifel(
                L.eq(L.len_(e.v("utypes")), L.int_(1)),
                [L.push(e.v("names"), e.v("ualias"))],
                [L.range_(L.len_(e.v("utypes")), "k", L.push(e.v("names"), L.s("unnest")))],
            ),
            L.if_(
                e.fld(u, "with_ordinality"),
                L.push(e.v("utypes"), simple(L, "i64")),
                L.push(e.v("names"), L.s("ordinality")),
            ),
            L.if_(
                L.lt(L.len_(e.v("names")), L.len_(e.fld(u, "columns"))),
                cerr(
                    L,
                    c,
                    e.v("upath"),
                    "unnest has ",
                    L.to_s(L.len_(e.v("names"))),
                    " columns but ",
                    L.to_s(L.len_(e.fld(u, "columns"))),
                    " aliases were given",
                ),
            ),
            L.range_(
                L.len_(e.v("names")),
                "k",
                L.if_(
                    L.lt(e.v("k"), L.len_(e.fld(u, "columns"))),
                    L.lset(e.v("names"), e.v("k"), L.get(e.fld(u, "columns"), e.v("k"))),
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
                            e.v("upath"),
                            "unnest has multiple columns named ",
                            mariadb_expr.quoted(L, e.v("n")),
                            ", give them column aliases",
                        )
                    ],
                    [L.push(e.v("seen"), e.v("n"))],
                ),
            ),
            e.let(
                "qi",
                L.m(
                    c,
                    "push_query_arg",
                    L.var(
                        "query_arg",
                        "table",
                        L.mk(
                            "query_arg_table",
                            p("name", e.fld(u, "param")),
                            p("templates", L.call("list_param_templates", e.fld(u, "types"))),
                            p("names", e.v("names")),
                            p("with_ordinality", e.fld(u, "with_ordinality")),
                        ),
                    ),
                ),
            ),
            ts(L, e.v("out"), L.cat(MARKER, "T", L.to_s(e.v("qi")), MARKER)),
            e.let("ufields", L.new_list("bt")),
            L.range_(
                L.len_(e.v("names")),
                "k",
                L.push(
                    e.v("ufields"),
                    L.mk(
                        "bt",
                        p("binding", mk_binding(L, L.get(e.v("names"), e.v("k")), L.s(""))),
                        p("type", L.get(e.v("utypes"), e.v("k"))),
                    ),
                ),
            ),
            e.v("ufields"),
        )

    def named_source_build():
        c, pth, src = L.a(0), L.a(1), L.a(2)
        return [
            e.let("out", tok(L)),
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
                                L.if_(
                                    L.not_(L.is_some(e.fld(src, "alias"))),
                                    cerr(L, c, pth, "MariaDB requires derived tables to have an alias"),
                                ),
                                e.let(
                                    "sb",
                                    L.call(
                                        "select_build",
                                        e.tup(e.v("js"), c, pp(L, pth, "From subselect"), L.var("res_count", "many")),
                                    ),
                                ),
                                ts(L, e.v("out"), "("),
                                ts(L, e.v("out"), e.fld(e.v("sb"), "sql")),
                                ts(L, e.v("out"), ")"),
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
                                        pp(L, pth, "From"),
                                        "No table with id ",
                                        table_ref_debug(L, e.v("js")),
                                        " in version",
                                    ),
                                    L.ret(empty_built(L)),
                                ),
                                e.let("info", lookup_table(L, c, e.v("js"))),
                                tid(L, e.v("out"), L.g(e.v("info"), "sql_name")),
                                e.let("tfs", L.new_list("bt")),
                                L.each(
                                    L.g(e.v("info"), "fields"),
                                    "tf",
                                    L.push(
                                        e.v("tfs"),
                                        L.mk(
                                            "bt",
                                            p("binding", mk_binding(L, e.fld(e.v("tf"), "field_id"), e.v("js"))),
                                            p("type", e.fld(e.v("tf"), "type")),
                                        ),
                                    ),
                                ),
                                e.v("tfs"),
                            ),
                        ),
                        ("empty", L.new_list("bt")),
                        ("unnest", unnest_case()),
                    ],
                ),
            ),
            e.match_of(
                e.fld(src, "alias"),
                "al",
                None,
                ("none", L.ret(built(L, e.v("fields"), text(L, e.v("out"))))),
                (
                    "some",
                    e.seq(
                        ts(L, e.v("out"), "as"),
                        tid(L, e.v("out"), e.v("al")),
                        L.if_(
                            L.is_tag(e.fld(src, "source"), ["table"]),
                            e.call_m(L.g(c, "table_aliases"), "put", e.tup(e.v("al"), e.v("tkey"))),
                        ),
                        e.let("aliased", L.new_list("bt")),
                        L.each(
                            e.v("fields"),
                            "af",
                            L.push(
                                e.v("aliased"),
                                L.mk(
                                    "bt",
                                    p("binding", mk_binding(L, e.fld(e.v("af"), "binding", "id"), e.v("al"))),
                                    p("type", e.fld(e.v("af"), "type")),
                                ),
                            ),
                        ),
                        L.ret(built(L, e.v("aliased"), text(L, e.v("out")))),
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
                check = L.call("check_limit_type", e.tup(c, e.v("lpath"), e.fld(e.v("lb"), "type")))
            else:
                check = L.drop(
                    L.call(
                        "check_general_same",
                        e.tup(c, e.v("lpath"), e.fld(e.v("lb"), "type"), one_bt(L, simple(L, "i64"))),
                    )
                )
            stmts.append(
                e.match_of(
                    g(clause),
                    "lo",
                    e.seq(),
                    (
                        "some",
                        e.seq(
                            L.call("check_limit_arg", e.tup(c, pth, e.v("lo"))),
                            ts(L, out, clause),
                            e.let("lpath", pp(L, pth, label)),
                            e.let("lb", build(L, c, e.v("lpath"), scope, e.v("lo"))),
                            check,
                            ts(L, out, e.fld(e.v("lb"), "sql")),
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

        out = e.v("out")
        scope = e.v("scope")
        return [
            e.let(
                "with_text",
                L.match(
                    g("with"),
                    "w",
                    [("some", L.some("str", L.call("with_build", e.tup(c, pth, e.v("w")))))],
                    L.none("str"),
                ),
            ),
            e.let("out", tok(L)),
            e.let("scope", L.call("scope_new")),
            L.cell("ot", L.new_list("bt")),
            e.match_of(
                g("first"),
                "first",
                None,
                (
                    "some",
                    e.seq(
                        L.if_(
                            L.or_(
                                L.not_(L.is_tag(e.fld(g("table"), "source"), ["empty"])),
                                L.lt(L.int_(0), L.len_(g("returning"))),
                            ),
                            cerr(L, c, pth, "A select with a first query can't have its own source or outputs"),
                        ),
                        e.let(
                            "fb",
                            L.call(
                                "select_build",
                                e.tup(e.v("first"), c, pp(L, pth, "First"), L.var("res_count", "many")),
                            ),
                        ),
                        ts(L, out, "("),
                        ts(L, out, e.fld(e.v("fb"), "sql")),
                        ts(L, out, ")"),
                        L.cset("ot", e.fld(e.v("fb"), "type")),
                    ),
                ),
                (
                    "none",
                    e.seq(
                        e.let("src", L.call("named_source_build", e.tup(c, pth, g("table")))),
                        L.each(
                            e.fld(e.v("src"), "type"),
                            "sf",
                            put(L, scope, e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type")),
                        ),
                        e.let("joins", L.call("joins_build", e.tup(c, pth, g("join"), scope))),
                        ts(L, out, "select"),
                        L.if_(g("distinct"), ts(L, out, "distinct")),
                        L.if_(
                            L.eq(L.len_(g("returning")), L.int_(0)),
                            cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
                        ),
                        L.cset(
                            "ot",
                            L.call("returning_values_build", e.tup(c, pth, scope, out, g("returning"), rc)),
                        ),
                        L.if_(
                            L.not_(L.is_tag(e.fld(g("table"), "source"), ["empty"])),
                            ts(L, out, "from"),
                            ts(L, out, e.fld(e.v("src"), "sql")),
                            ts(L, out, e.v("joins")),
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
                                comma(L, out, e.v("wi")),
                                e.let(
                                    "wsql",
                                    L.call(
                                        "window_spec_build",
                                        e.tup(
                                            c,
                                            pp(L, pth, "Window ", e.fld(e.v("nw"), "name")),
                                            scope,
                                            e.fld(e.v("nw"), "spec"),
                                        ),
                                    ),
                                ),
                                tid(L, out, e.fld(e.v("nw"), "name")),
                                ts(L, out, "as ("),
                                ts(L, out, e.v("wsql")),
                                ts(L, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("order_scope", L.call("scope_clone", scope)),
            L.each(
                L.cv("ot"),
                "ost",
                L.if_(
                    L.not_(L.eq(e.fld(e.v("ost"), "binding", "id"), L.s(""))),
                    put(
                        L,
                        e.v("order_scope"),
                        mk_binding(L, e.fld(e.v("ost"), "binding", "id"), L.s("")),
                        e.fld(e.v("ost"), "type"),
                    ),
                ),
            ),
            junctions_clause(L, out, c, pth, g("junctions")),
            order_clause(L, out, c, pth, g("order"), e.v("order_scope")),
            *limit_offset(q, c, pth, out, scope, g, True),
            e.match_of(
                g("fetch"),
                "fetch",
                e.seq(),
                (
                    "some",
                    e.seq(
                        L.if_(L.is_some(g("limit")), cerr(L, c, pth, "A select can't have both `limit` and `fetch`")),
                        L.if_(
                            L.and_(e.fld(e.v("fetch"), "with_ties"), L.eq(L.len_(g("order")), L.int_(0))),
                            cerr(L, c, pth, "`fetch ... with ties` requires `order by`"),
                        ),
                        ts(L, out, "fetch first"),
                        e.match_of(
                            e.fld(e.v("fetch"), "quantity"),
                            "fq",
                            e.seq(),
                            (
                                "some",
                                e.seq(
                                    L.call("check_limit_arg", e.tup(c, pth, e.v("fq"))),
                                    e.let("fpath", pp(L, pth, "Fetch")),
                                    e.let("fqb", build(L, c, e.v("fpath"), scope, e.v("fq"))),
                                    L.call("check_limit_type", e.tup(c, e.v("fpath"), e.fld(e.v("fqb"), "type"))),
                                    ts(L, out, e.fld(e.v("fqb"), "sql")),
                                ),
                            ),
                        ),
                        ts(
                            L,
                            out,
                            L.cond(e.fld(e.v("fetch"), "with_ties"), L.s("rows with ties"), L.s("rows only")),
                        ),
                    ),
                ),
            ),
            e.match_of(
                g("lock"),
                "lk",
                e.seq(),
                ("some", ts(L, out, L.match(e.v("lk"), "_", [(t, L.s(s)) for t, s in LOCKS]))),
            ),
            e.match_of(
                e.v("with_text"),
                "wt",
                None,
                ("none", L.ret(built(L, L.cv("ot"), text(L, out)))),
                (
                    "some",
                    e.seq(
                        e.let("wrapped", tok(L)),
                        ts(L, e.v("wrapped"), e.v("wt")),
                        ts(L, e.v("wrapped"), text(L, out)),
                        L.ret(built(L, L.cv("ot"), text(L, e.v("wrapped")))),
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
                    L.eq(L.len_(L.g(e.v("arg"), "get_returning")), L.int_(1)),
                    L.call("is_computed", e.fld(L.get(L.g(e.v("arg"), "get_returning"), L.int_(0)), "e")),
                )
            )
        ],
    )

    def select_body_build_internal():
        q, c, inject, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3), L.a(4)

        def g(f):
            return L.g(q, "get_" + f)

        out = e.v("out")
        scope = e.v("scope")
        return [
            e.let("src", L.call("named_source_build", e.tup(c, pth, g("table")))),
            e.let("scope", L.call("scope_clone", inject)),
            L.each(
                e.fld(e.v("src"), "type"), "sf", put(L, scope, e.fld(e.v("sf"), "binding"), e.fld(e.v("sf"), "type"))
            ),
            e.let("joins", L.call("joins_build", e.tup(c, pth, g("join"), scope))),
            e.let("out", tok(L)),
            ts(L, out, "select"),
            L.if_(g("distinct"), ts(L, out, "distinct")),
            L.if_(
                L.eq(L.len_(g("returning")), L.int_(0)),
                cerr(L, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            L.cell("ot", L.call("returning_values_build", e.tup(c, pth, scope, out, g("returning"), rc))),
            ts(L, out, "from"),
            ts(L, out, e.fld(e.v("src"), "sql")),
            ts(L, out, e.v("joins")),
            where_clause(L, out, c, pth, g("where_"), scope),
            *group_scope(L, scope, L.cv("ot")),
            group_having(L, out, c, pth, g("group"), g("having")),
            order_clause(L, out, c, pth, g("order"), scope),
            *limit_offset(q, c, pth, out, scope, g, False),
            e.let(
                "out2",
                L.cond(
                    L.and_(
                        L.lt(L.int_(0), L.len_(g("junctions"))),
                        L.or_(L.lt(L.int_(0), L.len_(g("order"))), L.is_some(g("limit")), L.is_some(g("offset"))),
                    ),
                    L.val(
                        e.let("wrapped", tok(L)),
                        ts(L, e.v("wrapped"), "("),
                        ts(L, e.v("wrapped"), text(L, out)),
                        ts(L, e.v("wrapped"), ")"),
                        e.v("wrapped"),
                    ),
                    out,
                ),
            ),
            junctions_clause(L, e.v("out2"), c, pth, g("junctions")),
            L.ret(built(L, L.cv("ot"), text(L, e.v("out2")))),
        ]

    L.func(
        "select_body_build_internal",
        ("tup", "select_body", "qctx", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )


# ---- insert.rs, update.rs, delete.rs


def declare_statements(L):
    e = L.e

    def frkey(f):
        return L.cat(e.fld(f, "table_id"), SEP, e.fld(f, "field_id"))

    def table_scope(alias):
        """`scope`: the table's fields, bound under `alias` (an opt str expr) when given."""
        tkey = L.g(L.a(0), "get_table")
        return [
            e.let("scope", L.call("scope_new")),
            L.each(
                L.g(e.v("info"), "fields"),
                "tf",
                put(
                    L,
                    e.v("scope"),
                    mk_binding(
                        L,
                        e.fld(e.v("tf"), "field_id"),
                        tkey if alias is None else L.match(alias, "al", [("some", e.v("al"))], tkey),
                    ),
                    e.fld(e.v("tf"), "type"),
                ),
            ),
        ]

    def missing_check(c, pth, seen):
        """Errors for the table's non-optional fields without a default not in `seen` (field ref keys)."""
        return L.each(
            L.g(e.v("info"), "fields"),
            "tf",
            e.let("tfr", L.mk("field_ref", p("field_id", e.fld(e.v("tf"), "field_id")), p("table_id", e.v("tkey")))),
            L.if_(
                L.and_(
                    L.not_(e.fld(e.v("tf"), "type", "opt")),
                    L.not_(e.fld(e.v("tf"), "has_default")),
                    L.not_(contains(L, seen, lambda x: x, frkey(e.v("tfr")))),
                ),
                cerr(
                    L,
                    c,
                    pth,
                    "Field ",
                    field_ref_debug(L, e.v("tfr")),
                    " is a non-optional field but is missing in insert",
                ),
            ),
        )

    def insert_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)

        def g(f):
            return L.g(q, "get_" + f)

        out = e.v("out")

        def tfield(f):
            return L.call("table_field_of", e.tup(e.v("tkey"), e.v("info"), f))

        def unknown_field(f):
            return cerr(
                L, c, pth, "Unknown field ", field_ref_debug(L, f), " for insert into ", table_ref_debug(L, g("table"))
            )

        return [
            unknown_table(L, "insert"),
            e.let("info", lookup_table(L, c, g("table"))),
            e.let("tkey", g("table")),
            *table_scope(None),
            e.let("out", tok(L)),
            e.match_of(
                g("on_conflict"),
                "oc",
                None,
                (
                    "some",
                    e.match_of(
                        e.v("oc"),
                        "_",
                        None,
                        (
                            "replace",
                            e.seq(
                                L.if_(g("ignore"), cerr(L, c, pth, "`replace` can't be used with `ignore`")),
                                ts(L, out, "replace"),
                            ),
                        ),
                        ("duplicate_key_update", e.seq(ts(L, out, "insert"), L.if_(g("ignore"), ts(L, out, "ignore")))),
                    ),
                ),
                ("none", e.seq(ts(L, out, "insert"), L.if_(g("ignore"), ts(L, out, "ignore")))),
            ),
            ts(L, out, "into"),
            tid(L, out, L.g(e.v("info"), "sql_name")),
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
                        e.let("scols", e.fld(e.v("src"), "columns")),
                        e.let("seen", L.new_list("str")),
                        L.each(
                            e.v("scols"),
                            "sc",
                            L.ifel(
                                contains(L, e.v("seen"), lambda x: x, frkey(e.v("sc"))),
                                [cerr(L, c, pth, "Duplicate field ", field_ref_debug(L, e.v("sc")), " in insert")],
                                [L.push(e.v("seen"), frkey(e.v("sc")))],
                            ),
                        ),
                        missing_check(c, pth, e.v("seen")),
                        ts(L, out, "("),
                        L.cell("good", L.true()),
                        counted(
                            L,
                            "ci",
                            e.v("scols"),
                            "sc",
                            comma(L, out, e.v("ci")),
                            e.match_of(
                                tfield(e.v("sc")),
                                "fi",
                                None,
                                ("none", e.seq(unknown_field(e.v("sc")), L.cset("good", L.false()))),
                                ("some", tid(L, out, e.fld(e.v("fi"), "sql_name"))),
                            ),
                        ),
                        ts(L, out, ")"),
                        e.let("ssel", e.fld(e.v("src"), "select")),
                        e.let(
                            "sb",
                            L.call(
                                "select_build",
                                e.tup(e.v("ssel"), c, pp(L, pth, "Insert select"), L.var("res_count", "many")),
                            ),
                        ),
                        L.ifel(
                            L.not_(L.eq(L.len_(e.fld(e.v("sb"), "type")), L.len_(e.v("scols")))),
                            [
                                cerr(
                                    L,
                                    c,
                                    pth,
                                    "Insert select returns ",
                                    L.to_s(L.len_(e.fld(e.v("sb"), "type"))),
                                    " columns but ",
                                    L.to_s(L.len_(e.v("scols"))),
                                    " columns were specified",
                                )
                            ],
                            [
                                L.if_(
                                    L.cv("good"),
                                    L.range_(
                                        L.len_(e.fld(e.v("sb"), "type")),
                                        "k",
                                        e.let("fi", L.unwrap(tfield(L.get(e.v("scols"), e.v("k"))), "insert column")),
                                        e.let("srets", L.g(e.v("ssel"), "get_returning")),
                                        L.call(
                                            "check_assignable_expr",
                                            e.tup(
                                                L.m(c, "errs"),
                                                pth,
                                                e.fld(e.v("fi"), "type"),
                                                one_bt(L, e.fld(L.get(e.fld(e.v("sb"), "type"), e.v("k")), "type")),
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
                        ts(L, out, e.fld(e.v("sb"), "sql")),
                    ),
                ),
            ),
            L.if_(
                L.not_(L.is_tag(g("source"), ["select"])),
                e.let("inserting", L.new_list("str")),
                e.let("column_infos", L.new_list("field_info")),
                e.let("column_refs", L.new_list("field_ref")),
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
                                L.push(e.v("column_refs"), e.v("col")),
                                L.ifel(
                                    contains(L, e.v("inserting"), lambda x: x, frkey(e.v("col"))),
                                    [cerr(L, c, pth, "Duplicate field ", field_ref_debug(L, e.v("col")), " in insert")],
                                    [L.push(e.v("inserting"), frkey(e.v("col")))],
                                ),
                            ),
                        ),
                    ),
                ),
                missing_check(c, pth, e.v("inserting")),
                L.if_(
                    L.eq(L.len_(e.v("column_infos")), L.len_(e.v("columns"))),
                    ts(L, out, "("),
                    counted(
                        L,
                        "ci",
                        e.v("column_infos"),
                        "fi",
                        comma(L, out, e.v("ci")),
                        tid(L, out, e.fld(e.v("fi"), "sql_name")),
                    ),
                    ts(L, out, ") values"),
                    counted(
                        L,
                        "rii",
                        e.v("rows"),
                        "row",
                        e.mb.labeled(
                            "rl",
                            e.seq(
                                comma(L, out, e.v("rii")),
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
                                ts(L, out, "("),
                                L.range_(
                                    L.len_(e.v("row")),
                                    "k",
                                    comma(L, out, e.v("k")),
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
                                            field_ref_debug(L, L.get(e.v("column_refs"), e.v("k"))),
                                            ")",
                                        ),
                                    ),
                                    e.let("vb", build(L, c, e.v("vpath"), e.v("scope"), e.v("val"))),
                                    L.call(
                                        "check_assignable_expr",
                                        e.tup(
                                            L.m(c, "errs"),
                                            e.v("vpath"),
                                            e.fld(e.v("fi"), "type"),
                                            e.fld(e.v("vb"), "type"),
                                            L.some("expr", e.v("val")),
                                        ),
                                    ),
                                    ts(L, out, e.fld(e.v("vb"), "sql")),
                                ),
                                ts(L, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            e.match_of(
                g("on_conflict"),
                "oc",
                e.seq(),
                (
                    "some",
                    e.match_of(
                        e.v("oc"),
                        "set",
                        e.seq(),
                        (
                            "duplicate_key_update",
                            e.seq(
                                ts(L, out, "on duplicate key update"),
                                L.m(c, "set_in_duplicate_key_update", L.true()),
                                L.call("set_build", e.tup(c, pth, e.v("scope"), out, e.v("set"), L.false())),
                                L.m(c, "set_in_duplicate_key_update", L.false()),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("has_returning", L.lt(L.int_(0), L.len_(g("returning")))),
            L.if_(
                L.and_(e.v("has_returning"), L.is_tag(rc, ["one"])),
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
                    L.or_(L.lt(L.int_(1), L.len_(e.v("rows"))), L.is_tag(g("source"), ["select"])),
                    cerr(L, c, pth, "This insert can return more than one row, so the result count can't be one"),
                ),
            ),
            L.if_(
                L.and_(e.v("has_returning"), L.is_tag(rc, ["maybe_one"]), L.lt(L.int_(1), L.len_(e.v("rows")))),
                cerr(L, c, pth, "This insert returns more than one row, so the result count can't be at most one"),
            ),
            e.let("out_type", L.call("returning_build", e.tup(c, pth, e.v("scope"), out, g("returning"), rc))),
            L.ret(built(L, e.v("out_type"), text(L, out))),
        ]

    L.func("insert_build", ("tup", "insert", "qctx", ("list", "str"), "res_count"), "built", insert_build)

    def aliased(q, c):
        return [
            e.let("info", lookup_table(L, c, L.g(q, "get_table"))),
            *table_scope(L.g(q, "get_alias")),
            e.match_of(
                L.g(q, "get_alias"),
                "al",
                e.seq(),
                ("some", e.call_m(L.g(c, "table_aliases"), "put", e.tup(e.v("al"), L.g(q, "get_table")))),
            ),
            e.let("joins", L.call("joins_build", e.tup(c, L.a(2), L.g(q, "get_join"), e.v("scope")))),
        ]

    def update_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
        out = e.v("out")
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
            e.let("out", tok(L)),
            ts(L, out, "update"),
            tid(L, out, L.g(e.v("info"), "sql_name")),
            e.match_of(L.g(q, "get_alias"), "al", e.seq(), ("some", e.seq(ts(L, out, "as"), tid(L, out, e.v("al"))))),
            ts(L, out, e.v("joins")),
            ts(L, out, "set"),
            e.let("values", L.new_list("set_pair")),
            L.each(
                L.g(q, "get_values"),
                "uv",
                L.push(
                    e.v("values"),
                    e.match_of(
                        L.g(q, "get_alias"),
                        "al",
                        None,
                        ("none", e.v("uv")),
                        (
                            "some",
                            L.cond(
                                L.eq(e.fld(e.v("uv"), "field", "table_id"), L.g(q, "get_table")),
                                L.mk(
                                    "set_pair",
                                    p(
                                        "field",
                                        L.mk(
                                            "field_ref",
                                            p("field_id", e.fld(e.v("uv"), "field", "field_id")),
                                            p("table_id", e.v("al")),
                                        ),
                                    ),
                                    p("value", e.fld(e.v("uv"), "value")),
                                ),
                                e.v("uv"),
                            ),
                        ),
                    ),
                ),
            ),
            L.call("set_build", e.tup(c, pth, e.v("scope"), out, e.v("values"), L.true())),
            where_clause(L, out, c, pth, L.g(q, "get_where_"), e.v("scope")),
            L.if_(
                L.and_(
                    L.lt(L.int_(0), L.len_(L.g(q, "get_join"))),
                    L.or_(L.lt(L.int_(0), L.len_(L.g(q, "get_order"))), L.is_some(L.g(q, "get_limit"))),
                ),
                cerr(L, c, pth, "MariaDB doesn't support `order by` or `limit` in updates with joins"),
            ),
            L.call("order_limit_build", e.tup(c, pth, e.v("scope"), out, L.g(q, "get_order"), L.g(q, "get_limit"))),
            L.ret(built(L, L.new_list("bt"), text(L, out))),
        ]

    L.func("update_build", ("tup", "update", "qctx", ("list", "str"), "res_count"), "built", update_build)

    def delete_build():
        q, c, pth, rc = L.a(0), L.a(1), L.a(2), L.a(3)
        out = e.v("out")

        def g(f):
            return L.g(q, "get_" + f)

        return [
            unknown_table(L, "delete"),
            *aliased(q, c),
            e.let("out", tok(L)),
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
                                L.match(g("alias"), "al", [("some", e.v("al"))], L.g(e.v("info"), "sql_name")),
                            )
                        ],
                        [
                            counted(
                                L,
                                "ti",
                                g("targets"),
                                "tg",
                                comma(L, out, e.v("ti")),
                                L.if_(
                                    L.and_(
                                        L.not_(e.call_m(L.g(c, "table_aliases"), "has", e.v("tg"))),
                                        L.not_(has_table(L, c, e.v("tg"))),
                                    ),
                                    cerr(
                                        L, c, pth, "Delete target ", e.v("tg"), " isn't a table or alias in the query"
                                    ),
                                ),
                                tid(L, out, e.v("tg")),
                            )
                        ],
                    ),
                    ts(L, out, "from"),
                    tid(L, out, L.g(e.v("info"), "sql_name")),
                    e.match_of(g("alias"), "al", e.seq(), ("some", e.seq(ts(L, out, "as"), tid(L, out, e.v("al"))))),
                    ts(L, out, e.v("joins")),
                ],
                [ts(L, out, "delete from"), tid(L, out, L.g(e.v("info"), "sql_name"))],
            ),
            where_clause(L, out, c, pth, g("where_"), e.v("scope")),
            L.call("order_limit_build", e.tup(c, pth, e.v("scope"), out, g("order"), g("limit"))),
            e.let("out_type", L.call("returning_build", e.tup(c, pth, e.v("scope"), out, g("returning"), rc))),
            L.ret(built(L, e.v("out_type"), text(L, out))),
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


def declare_builders(L):
    e, mb = L.e, L.mb

    def add_order(obj):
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
        lambda: [L.push(L.inner("windows"), L.mk("named_window", p("name", L.a(0)), p("spec", L.a(1))))],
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
            *dup_check(L, "insert", "id"),
            L.ret(
                L.new(
                    "insert",
                    p("ignore", L.false()),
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
            *dup_check(L, "update", "id"),
            L.ret(
                L.new(
                    "update",
                    p("alias", L.none("str")),
                    p("join", L.new_list("join")),
                    p("limit", L.none("expr")),
                    p("order", L.new_list("order_by")),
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
                    p("join", L.new_list("join")),
                    p("limit", L.none("expr")),
                    p("order", L.new_list("order_by")),
                    p("returning", L.new_list("returning")),
                    p("table", L.g(e.v("arg"), "id")),
                    p("targets", L.new_list("str")),
                    p("where_", L.none("expr")),
                )
            )
        ],
    )

    def query(kind, name, rc, res_name):
        return L.mk(
            "query",
            p("name", name),
            p("body", L.var("query_body", kind, L.a(0))),
            p("res_count", rc),
            p("res_name", res_name),
        )

    for kind in ["delete", "insert", "select", "select_body", "update"]:
        L.func("body_" + kind, kind, "query_body", lambda kind=kind: [L.ret(L.var("query_body", kind, e.v("arg")))])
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
    L.func("join_source_subsel", "select", "join_source", lambda: [L.ret(L.var("join_source", "subsel", e.v("arg")))])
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
                        p("param", L.a(0)),
                        p("types", L.a(1)),
                        p("with_ordinality", L.a(2)),
                        p("columns", L.a(3)),
                    ),
                )
            )
        ],
    )
    L.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "join_condition")),
        "join",
        lambda: [L.ret(L.mk("join", p("condition", L.a(2)), p("source", L.a(1)), p("type", L.a(0))))],
    )
    L.func("join_condition_natural", "()", "join_condition", lambda: [L.ret(L.var("join_condition", "natural"))])
    L.func("join_condition_on", "expr", "join_condition", lambda: [L.ret(L.var("join_condition", "on", e.v("arg")))])
    L.func(
        "join_condition_using",
        ("list", "str"),
        "join_condition",
        lambda: [L.ret(L.var("join_condition", "using", e.v("arg")))],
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
        lambda: [L.ret(L.new("cte", p("body", L.a(1)), p("columns", L.new_list("cte_column")), p("table_id", L.a(0))))],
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
    L.func("returning", ("tup", "expr", ("opt", "str")), "returning", lambda: [L.ret(returning(L, L.a(0), L.a(1)))])
    L.func(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [L.ret(L.mk("select_fetch", p("quantity", L.a(0)), p("with_ties", L.a(1))))],
    )


# ---- generate: queries against a version


def declare_generate(L):
    e, mb = L.e, L.mb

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
                    e.let("ft", L.g(e.v("f"), "type")),
                    L.push(
                        e.v("fis"),
                        L.mk(
                            "field_info",
                            p("field_id", L.g(e.v("f"), "id")),
                            p(
                                "has_default",
                                L.or_(e.fld(e.v("ft"), "auto_increment"), L.is_some(e.fld(e.v("ft"), "default"))),
                            ),
                            p("sql_name", L.g(e.v("f"), "id")),
                            p("type", e.fld(e.v("ft"), "type")),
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

    def b2i(x):
        return mb.as_(x, mb.types_int())

    # the SQL split at the markers (`\x01<i>\x01`, `\x01L<i>\x01`, `\x01T<i>\x01`), each marker replaced by its
    # argument (generate's `split(PARAM_MARKER)`)
    L.func(
        "sql_parts",
        ("tup", "str", ("list", "query_arg")),
        ("list", "query_part"),
        lambda: [
            e.let("parts", L.new_list("query_part")),
            L.cell("cur", e.list_new(mb.types_byte())),
            L.cell("odd", L.false()),
            L.each(
                e.call(mb.eval_str_utf8(), L.a(0)),
                "x",
                L.ifel(
                    L.eq(b2i(e.v("x")), L.int_(1)),
                    [
                        L.ifel(
                            L.cv("odd"),
                            [
                                e.let("digits", L.cv("cur")),
                                e.let(
                                    "start",
                                    L.cond(
                                        L.or_(
                                            L.eq(b2i(L.get(e.v("digits"), L.int_(0))), L.int_(ord("L"))),
                                            L.eq(b2i(L.get(e.v("digits"), L.int_(0))), L.int_(ord("T"))),
                                        ),
                                        L.int_(1),
                                        L.int_(0),
                                    ),
                                ),
                                L.cell("n", L.int_(0)),
                                L.range_(
                                    L.len_(e.v("digits")),
                                    "k",
                                    L.if_(
                                        L.not_(L.lt(e.v("k"), e.v("start"))),
                                        L.cset(
                                            "n",
                                            L.add(
                                                mb.operator_mul(L.cv("n"), L.int_(10)),
                                                L.sub(b2i(L.get(e.v("digits"), e.v("k"))), L.int_(ord("0"))),
                                            ),
                                        ),
                                    ),
                                ),
                                L.push(e.v("parts"), L.var("query_part", "arg", L.get(L.a(1), L.cv("n")))),
                            ],
                            [L.push(e.v("parts"), L.var("query_part", "text", L.call("utf8", L.cv("cur"))))],
                        ),
                        L.cset("odd", L.not_(L.cv("odd"))),
                        L.cset("cur", e.list_new(mb.types_byte())),
                    ],
                    [L.push(L.cv("cur"), e.v("x"))],
                ),
            ),
            L.push(e.v("parts"), L.var("query_part", "text", L.call("utf8", L.cv("cur")))),
            L.ret(e.v("parts")),
        ],
    )

    def build_query():
        q = L.a(1)
        return [
            *query_head(L, q),
            e.let("errs2", L.m(e.v("qc"), "errs")),
            e.let("returns", L.new_list("column")),
            e.let(
                "single",
                L.and_(L.eq(L.len_(e.fld(e.v("res"), "type")), L.int_(1)), L.not_(L.is_some(e.fld(q, "res_name")))),
            ),
            counted(
                L,
                "ri",
                e.fld(e.v("res"), "type"),
                "rt",
                e.mb.labeled(
                    "rl",
                    e.seq(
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
                        p("name", e.fld(q, "name")),
                        p("parts", L.call("sql_parts", e.tup(e.fld(e.v("res"), "sql"), L.g(e.v("qc"), "query_args")))),
                        p("args", L.g(e.v("qc"), "args")),
                        p("returns", e.v("returns")),
                        p("res_count", e.fld(q, "res_count")),
                        p("res_name", e.fld(q, "res_name")),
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


def exports(L):
    e = L.e

    def f(name):
        return e.fld(e.v("F_" + name), "func")

    def t(name):
        return L.T(name)

    def group(prefix, tags):
        return e.rec(*[p(tag, f(prefix + "_" + tag)) for tag in tags])

    return e.rec(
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
        p(
            "table",
            e.rec(
                p("type", t("table")),
                p("field", f("table_field")),
                p("index", f("table_index")),
                p("unique_index", f("table_unique_index")),
                p("primary_key", f("table_primary_key")),
                p("foreign_key", f("table_foreign_key")),
                p("renamed_from", f("table_renamed_from")),
            ),
        ),
        p("field", e.rec(p("type", t("field")), p("renamed_from", f("field_renamed_from")))),
        p("index", e.rec(p("type", t("index")), p("renamed_from", f("index_renamed_from")))),
        p(
            "constraint",
            e.rec(
                p("type", t("constraint")),
                p("renamed_from", f("constraint_renamed_from")),
                p("on_delete", f("constraint_on_delete")),
                p("on_update", f("constraint_on_update")),
            ),
        ),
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
                p("simple", f("type_simple_of")),
                p("simple_type", t("type_simple")),
                *[p(n, f("type_" + n)) for n in TYPE_FNS],
            ),
        ),
        p("prims", e.rec(*[p(tag, f("prim_" + tag)) for tag in PRIMS])),
        p(
            "fields",
            e.rec(
                p("type", t("field_type")),
                p("variant_type", t("type_variant")),
                p("opt", f("field_opt")),
                p("auto_increment", f("field_auto_increment")),
                p("default", f("field_default")),
                p("max_len", f("field_max_len")),
                p("precision", f("field_precision")),
                p("scale", f("field_scale")),
                *[p(n, f("field_" + n)) for n in FIELD_FNS],
            ),
        ),
        p("fk_action", e.rec(p("type", t("fk_action")), *[p(tag, f("fk_action_" + tag)) for tag, _, _ in FK_ACTIONS])),
        p("expr", e.rec(*mariadb_expr.export_pairs(L))),
        p("res_count", e.rec(p("type", t("res_count")), *[p(tag, f("res_count_" + tag)) for tag, _ in RES_COUNTS])),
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
                p("fetch_type", t("select_fetch")),
                p("lock", group("select_lock", [tag for tag, _ in LOCKS])),
            ),
        ),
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
                    *([] if kind == "update" else [p("build_query_named_res", f(kind + "_build_query_named_res"))]),
                    p("build_migration", f(kind + "_build_migration")),
                    p("body", f("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
        p("insert_conflict", e.rec(p("type", t("insert_conflict")), p("replace", f("insert_conflict_replace")))),
        p("insert_source", e.rec(p("rows", f("insert_source_rows")), p("select", f("insert_source_select")))),
        p("join_type", group("join_type", JOIN_TYPES)),
        p(
            "join_condition",
            e.rec(
                p("type", t("join_condition")),
                p("natural", f("join_condition_natural")),
                p("on", f("join_condition_on")),
                p("using", f("join_condition_using")),
            ),
        ),
        p(
            "source",
            e.rec(
                p("named", f("named_source")),
                p("empty", f("join_source_empty")),
                p("table", f("join_source_table")),
                p("table_id", f("join_source_table_id")),
                p("subsel", f("join_source_subsel")),
                p("unnest", f("join_source_unnest")),
                p("join", f("join")),
                p("join_type", t("join")),
                p("named_type", t("named_source")),
            ),
        ),
        p("junction", e.rec(p("new", f("junction")), *[p(tag, f("junction_op_" + tag)) for tag, _ in JUNCTIONS])),
        p("cte", e.rec(p("type", t("cte")), p("new", f("cte_new")))),
        p("with", f("with_new")),
        p("returning", f("returning")),
        p("migrate", f("migrate")),
        p("build_query", f("build_query")),
        p("type_debug", f("type_debug")),
        p("order_type", t("order")),
        p("window_spec_type", t("window_spec")),
        p(
            "query_res",
            e.rec(p("type", t("query_res")), p("part_type", t("query_part")), p("arg_type", t("query_arg"))),
        ),
        p("migration_res", e.rec(p("type", t("migration_res")))),
    )


def declare_constructors(L):
    """Nullary constructors of the enums the exports name (`prim_<tag>`, `fk_action_<tag>`)."""
    for tag in PRIMS:
        L.func("prim_" + tag, "()", "type_prim", lambda tag=tag: [L.ret(L.var("type_prim", tag))])
    for tag, _, _ in FK_ACTIONS:
        L.func("fk_action_" + tag, "()", "fk_action", lambda tag=tag: [L.ret(L.var("fk_action", tag))])
