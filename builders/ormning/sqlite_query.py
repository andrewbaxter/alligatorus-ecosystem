"""good-ormning-sqlite.atz, query part: the statements of `sqlite/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`sqlite/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL text with `?N` parameters, the parameters (name and type, in placeholder
order) and the result columns."""

from functools import partial

from ..eco_mb import entry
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


def declare(library):
    builder, module_builder = library.builder, library.module_builder
    sqlite_expr.declare(library)
    library.enum("res_count", [t for t, _ in RES_COUNTS])
    library.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    library.union("index_hint", [("indexed_by", "str"), ("not_indexed", None)])
    library.enum("join_type", JOIN_TYPES)
    library.record("func_source", [("name", "str"), ("args", ("list", "expr"))])
    library.record("nested_join", [("base", "named_source"), ("joins", ("list", "join"))])
    library.union(
        "join_source",
        [
            ("empty", None),
            ("func", "func_source"),
            ("nested_join", "nested_join"),
            ("subsel", "select"),
            ("table", "str"),
        ],
    )
    library.record(
        "named_source", [("alias", ("opt", "str")), ("index_hint", ("opt", "index_hint")), ("source", "join_source")]
    )
    library.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    library.union("sb_join_source", [("func", "func_source"), ("subsel", "select_body"), ("table", "str")])
    library.record("sb_named_source", [("alias", ("opt", "str")), ("source", "sb_join_source")])
    library.record("sb_join", [("on", ("opt", "expr")), ("source", "sb_named_source"), ("type", "join_type")])
    library.enum("junction_op", [t for t, _, _ in JUNCTIONS])
    library.record("junction", [("body", "query_body"), ("op", "junction_op")])
    library.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    library.obj(
        "cte",
        [
            ("body", "query_body"),
            ("body_junctions", ("list", "junction")),
            ("columns", ("list", "cte_column")),
            ("table_id", "str"),
        ],
    )
    library.record("with", [("ctes", ("list", "cte")), ("recursive", "bool")])
    library.union(
        "query_body",
        [
            ("delete", "delete"),
            ("insert", "insert"),
            ("select", "select"),
            ("select_body", "select_body"),
            ("update", "update"),
        ],
    )
    library.record("set_pair", [("field", "field_ref"), ("value", "expr")])
    library.record("do_update", [("conflict", ("list", "field_ref")), ("set", ("list", "set_pair"))])
    library.union(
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
    library.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    library.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    library.union(
        "insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))]
    )
    library.obj(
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
    library.obj(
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
            ("index_hint", ("opt", "index_hint")),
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
            ("index_hint", ("opt", "index_hint")),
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
    for tag in JOIN_TYPES:
        library.func(
            "join_type_" + tag, "()", "join_type", lambda tag=tag: [library.ret(library.variant("join_type", tag))]
        )
    for tag, _, _ in JUNCTIONS:
        library.func(
            "junction_op_" + tag,
            "()",
            "junction_op",
            lambda tag=tag: [library.ret(library.variant("junction_op", tag))],
        )
    library.func(
        "junction_op_debug",
        "junction_op",
        "str",
        lambda: [library.ret(library.match(builder.use("arg"), "_", [(t, library.s(d)) for t, _, d in JUNCTIONS]))],
    )
    for tag in CONFLICTS:
        library.func(
            "insert_conflict_" + tag,
            "()",
            "insert_conflict",
            lambda tag=tag: [library.ret(library.variant("insert_conflict", tag))],
        )
    library.func(
        "index_hint_indexed_by",
        "str",
        "index_hint",
        lambda: [library.ret(library.variant("index_hint", "indexed_by", builder.use("arg")))],
    )
    library.func(
        "index_hint_not_indexed",
        "()",
        "index_hint",
        lambda: [library.ret(library.variant("index_hint", "not_indexed"))],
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

    def opt_bt(x):
        return library.mk(
            "bt",
            entry("binding", builder.field(x, "binding")),
            entry("type", library.with_flag(builder.field(x, "type"), "opt", library.true())),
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
        return library.match(op, "_", [(t, library.s(s)) for t, s, _ in JUNCTIONS])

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
                builder.let("column_types", library.new_list("type")),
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
                            builder.sequence(
                                library.push(builder.use("column_types"), builder.use("ct2")),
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
                library.cell("ji", library.int_(0)),
                library.each(
                    library.g(builder.use("cte"), "body_junctions"),
                    "j",
                    builder.let(
                        "jpath",
                        pp(
                            builder.use("cpath"),
                            "Junction clause ",
                            library.to_s(library.cv("ji")),
                            " - ",
                            library.call("junction_op_debug", builder.field(builder.use("j"), "op")),
                        ),
                    ),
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
                    library.ifel(
                        library.not_(
                            library.eq(
                                library.len_(builder.field(builder.use("jb"), "type")),
                                library.len_(builder.use("cols")),
                            )
                        ),
                        [
                            context_error(
                                library,
                                c,
                                builder.use("jpath"),
                                "Select returns ",
                                library.to_s(library.len_(builder.field(builder.use("jb"), "type"))),
                                " columns but the CTE needs exactly ",
                                library.to_s(library.len_(builder.use("cols"))),
                                " columns",
                            )
                        ],
                        [
                            library.range_(
                                library.len_(builder.field(builder.use("jb"), "type")),
                                "q",
                                library.if_(
                                    library.lt(builder.use("q"), library.len_(builder.use("column_types"))),
                                    library.call(
                                        "check_assignable",
                                        builder.tuple(
                                            library.g(c, "errs"),
                                            pp(builder.use("jpath"), "Select return ", library.to_s(builder.use("q"))),
                                            library.get(builder.use("column_types"), builder.use("q")),
                                            library.one_binding_type(
                                                builder.field(
                                                    library.get(
                                                        builder.field(builder.use("jb"), "type"), builder.use("q")
                                                    ),
                                                    "type",
                                                )
                                            ),
                                            library.none("expr"),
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
                builder.module_builder.labeled(
                    "jl",
                    builder.sequence(
                        builder.let(
                            "jpath",
                            pp(
                                pth,
                                "Junction clause ",
                                library.to_s(library.cv("ji")),
                                " - ",
                                library.call("junction_op_debug", builder.field(builder.use("j"), "op")),
                            ),
                        ),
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
                        library.if_(
                            library.not_(
                                library.eq(library.len_(builder.field(builder.use("jb"), "type")), library.len_(base))
                            ),
                            context_error(
                                library,
                                c,
                                builder.use("jpath"),
                                "Select returns ",
                                library.to_s(library.len_(builder.field(builder.use("jb"), "type"))),
                                " columns but the base select has ",
                                library.to_s(library.len_(base)),
                                " columns and these must match exactly",
                            ),
                            builder.module_builder.return_label("jl"),
                        ),
                        library.range_(
                            library.len_(builder.field(builder.use("jb"), "type")),
                            "q",
                            library.call(
                                "check_assignable",
                                builder.tuple(
                                    library.g(c, "errs"),
                                    pp(builder.use("jpath"), "Select return ", library.to_s(builder.use("q"))),
                                    builder.field(library.get(base, builder.use("q")), "type"),
                                    library.one_binding_type(
                                        builder.field(
                                            library.get(builder.field(builder.use("jb"), "type"), builder.use("q")),
                                            "type",
                                        )
                                    ),
                                    library.none("expr"),
                                ),
                            ),
                        ),
                        ts(builder.use("out"), builder.field(builder.use("jb"), "sql")),
                    ),
                ),
            ),
            library.ret(text(builder.use("out"))),
        ]

    library.func(
        "junction_build", ("tup", "qctx", ("list", "str"), ("list", "bt"), ("list", "junction")), "str", junction_build
    )

    # ---- select.rs

    def add_join_fields(fields_list, join_type, new_fields):
        """The crate's per-join-type scope update: `fields_list` is a list of bt being extended (nested joins) — given
        as statements over the list."""
        return library.match(
            join_type,
            "_",
            [
                ("inner", library.each(new_fields, "nf", library.push(fields_list, builder.use("nf")))),
                ("cross", library.each(new_fields, "nf", library.push(fields_list, builder.use("nf")))),
                ("left", library.each(new_fields, "nf", library.push(fields_list, opt_bt(builder.use("nf"))))),
                (
                    "right",
                    builder.sequence(
                        library.range_(
                            library.len_(fields_list),
                            "fo",
                            library.list_set(
                                fields_list, builder.use("fo"), opt_bt(library.get(fields_list, builder.use("fo")))
                            ),
                        ),
                        library.each(new_fields, "nf", library.push(fields_list, builder.use("nf"))),
                    ),
                ),
                (
                    "full",
                    builder.sequence(
                        library.range_(
                            library.len_(fields_list),
                            "fo",
                            library.list_set(
                                fields_list, builder.use("fo"), opt_bt(library.get(fields_list, builder.use("fo")))
                            ),
                        ),
                        library.each(new_fields, "nf", library.push(fields_list, opt_bt(builder.use("nf")))),
                    ),
                ),
            ],
        )

    def add_join_scope(scope, join_type, new_fields):
        def put(x):
            return library.call(
                "scope_put", builder.tuple(scope, builder.field(x, "binding"), builder.field(x, "type"))
            )

        return library.match(
            join_type,
            "_",
            [
                ("inner", library.each(new_fields, "nf", put(builder.use("nf")))),
                ("cross", library.each(new_fields, "nf", put(builder.use("nf")))),
                ("left", library.each(new_fields, "nf", put(opt_bt(builder.use("nf"))))),
                (
                    "right",
                    builder.sequence(
                        library.call("scope_opt_all", scope), library.each(new_fields, "nf", put(builder.use("nf")))
                    ),
                ),
                (
                    "full",
                    builder.sequence(
                        library.call("scope_opt_all", scope),
                        library.each(new_fields, "nf", put(opt_bt(builder.use("nf")))),
                    ),
                ),
            ],
        )

    def join_sql(t):
        return library.match(t, "_", [(k, library.s(v)) for k, v in JOIN_SQL.items()])

    def func_args(c, pth, out, args):
        return builder.sequence(
            library.cell("fai", library.int_(0)),
            library.each(
                args,
                "fa",
                library.if_(library.lt(library.int_(0), library.cv("fai")), ts(out, ",")),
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
                ts(out, builder.field(builder.use("fab"), "sql")),
            ),
        )

    def alias_fields(src_alias, fields, out, is_table, table_key):
        """Applies a source alias: `as "a"`, aliases a table, and rebinds the fields under the alias."""
        return builder.match_of(
            src_alias,
            "al",
            None,
            ("none", library.ret(built(fields, text(out)))),
            (
                "some",
                builder.sequence(
                    ts(out, "as"),
                    tid(out, builder.use("al")),
                    *(
                        [
                            library.if_(
                                is_table,
                                builder.call_method(
                                    library.g(library.a(0), "table_aliases"),
                                    "put",
                                    builder.tuple(builder.use("al"), table_key),
                                ),
                            )
                        ]
                        if is_table is not None
                        else []
                    ),
                    builder.let("aliased", library.new_list("bt")),
                    library.each(
                        fields,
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
                    library.ret(built(builder.use("aliased"), text(out))),
                ),
            ),
        )

    def named_source_build():
        c, pth, src = library.a(0), library.a(1), library.a(2)
        return [
            builder.let("out", tok()),
            builder.let("is_table", library.is_tag(builder.field(src, "source"), ["table"])),
            builder.let(
                "tkey", library.match(builder.field(src, "source"), "tk", [("table", builder.use("tk"))], library.s(""))
            ),
            builder.let(
                "fields",
                library.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            library.block_value(
                                builder.let(
                                    "sb",
                                    library.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("js"),
                                            c,
                                            pp(pth, "From subselect"),
                                            library.variant("res_count", "many"),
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
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                builder.let("fname", builder.field(builder.use("js"), "name")),
                                library.ifel(
                                    library.eq(builder.use("fname"), library.s("__good_ormning_rarray")),
                                    [func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args"))],
                                    [
                                        ts(builder.use("out"), builder.use("fname")),
                                        ts(builder.use("out"), "("),
                                        func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args")),
                                        ts(builder.use("out"), ")"),
                                    ],
                                ),
                                library.cond(
                                    library.or_(
                                        library.eq(builder.use("fname"), library.s("rarray")),
                                        library.eq(builder.use("fname"), library.s("__good_ormning_rarray")),
                                    ),
                                    library.block_value(
                                        builder.let(
                                            "value_t",
                                            library.cond(
                                                library.lt(
                                                    library.int_(0),
                                                    library.len_(builder.field(builder.use("js"), "args")),
                                                ),
                                                library.match(
                                                    library.g(
                                                        library.get(
                                                            builder.field(builder.use("js"), "args"), library.int_(0)
                                                        ),
                                                        "view",
                                                    ),
                                                    "pv",
                                                    [
                                                        (
                                                            "param",
                                                            library.some(
                                                                "type",
                                                                library.with_flag(
                                                                    builder.field(builder.use("pv"), "type"),
                                                                    "arr",
                                                                    library.false(),
                                                                ),
                                                            ),
                                                        )
                                                    ],
                                                    library.none("type"),
                                                ),
                                                library.none("type"),
                                            ),
                                        ),
                                        builder.match_of(
                                            builder.use("value_t"),
                                            "vt",
                                            None,
                                            (
                                                "none",
                                                builder.sequence(
                                                    context_error(
                                                        library,
                                                        c,
                                                        pp(pth, "From"),
                                                        "rarray requires a single array parameter argument",
                                                    ),
                                                    library.ret(library.empty_built()),
                                                ),
                                            ),
                                            ("some", builder.sequence()),
                                        ),
                                        library.new_list(
                                            "bt",
                                            library.mk(
                                                "bt",
                                                entry(
                                                    "binding",
                                                    library.mk(
                                                        "binding",
                                                        entry("id", library.s("value")),
                                                        entry("table_id", library.s("")),
                                                    ),
                                                ),
                                                entry("type", library.unwrap(builder.use("value_t"), "rarray type")),
                                            ),
                                        ),
                                    ),
                                    library.block_value(
                                        context_error(
                                            library,
                                            c,
                                            pp(pth, "From"),
                                            "Unsupported table function ",
                                            builder.use("fname"),
                                            ", its output columns aren't known (supported: rarray)",
                                        ),
                                        library.new_list("bt"),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "nested_join",
                            library.block_value(
                                builder.let(
                                    "base",
                                    library.call(
                                        "named_source_build",
                                        builder.tuple(c, pth, builder.field(builder.use("js"), "base")),
                                    ),
                                ),
                                builder.let("nfields", library.new_list("bt")),
                                library.each(
                                    builder.field(builder.use("base"), "type"),
                                    "bf",
                                    library.push(builder.use("nfields"), builder.use("bf")),
                                ),
                                builder.let("inner", tok()),
                                ts(builder.use("inner"), builder.field(builder.use("base"), "sql")),
                                library.cell("nj", library.int_(0)),
                                library.each(
                                    builder.field(builder.use("js"), "joins"),
                                    "j",
                                    builder.let("jpath", pp(pth, "Nested join ", library.to_s(library.cv("nj")))),
                                    library.cset("nj", library.add(library.cv("nj"), library.int_(1))),
                                    ts(builder.use("inner"), join_sql(builder.field(builder.use("j"), "type"))),
                                    builder.let(
                                        "jb",
                                        library.call(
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
                                                builder.let("jscope", library.call("scope_new")),
                                                library.each(
                                                    builder.use("nfields"),
                                                    "sf",
                                                    library.call(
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
                                                    library.build(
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
                        ("empty", library.new_list("bt")),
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

    library.func("named_source_build", ("tup", "qctx", ("list", "str"), "named_source"), "built", named_source_build)

    def select_build():
        q, c, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3)

        def g(f):
            return library.g(q, "get_" + f)

        return [
            builder.let("scope", library.call("scope_new")),
            builder.let("out", tok()),
            builder.match_of(
                g("with"),
                "w",
                builder.sequence(),
                ("some", ts(builder.use("out"), library.call("with_build", builder.tuple(c, pth, builder.use("w"))))),
            ),
            ts(builder.use("out"), "select"),
            library.if_(g("distinct"), ts(builder.use("out"), "distinct")),
            library.if_(
                library.eq(library.len_(g("returning")), library.int_(0)),
                context_error(library, c, pth, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let("src", library.call("named_source_build", builder.tuple(c, pth, g("table")))),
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
                g("join"),
                "j",
                builder.let("jpath", pp(pth, "Join ", library.to_s(library.cv("ji")))),
                library.cset("ji", library.add(library.cv("ji"), library.int_(1))),
                builder.let("jo", tok()),
                ts(builder.use("jo"), join_sql(builder.field(builder.use("j"), "type"))),
                builder.let(
                    "jb",
                    library.call(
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
                                library.build(
                                    c, pp(builder.use("jpath"), "On"), builder.use("scope"), builder.use("on")
                                ),
                            ),
                            library.call(
                                "check_bool",
                                builder.tuple(c, builder.use("jpath"), builder.field(builder.use("onb"), "type")),
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("jo"))),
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
            where_clause(library, builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            library.if_(
                library.lt(library.int_(0), library.len_(g("group"))),
                ts(builder.use("out"), "group by"),
                library.cell("gi", library.int_(0)),
                library.each(
                    g("group"),
                    "gx",
                    library.if_(library.lt(library.int_(0), library.cv("gi")), ts(builder.use("out"), ",")),
                    builder.let(
                        "gb",
                        library.build(
                            c,
                            pp(pth, "Group by ", library.to_s(library.cv("gi"))),
                            builder.use("scope"),
                            builder.use("gx"),
                        ),
                    ),
                    library.cset("gi", library.add(library.cv("gi"), library.int_(1))),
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
                        builder.let(
                            "hb", library.build(c, builder.use("hpath"), builder.use("scope"), builder.use("hv"))
                        ),
                        library.call(
                            "check_bool",
                            builder.tuple(c, builder.use("hpath"), builder.field(builder.use("hb"), "type")),
                        ),
                        ts(builder.use("out"), builder.field(builder.use("hb"), "sql")),
                    ),
                ),
            ),
            library.if_(
                library.lt(library.int_(0), library.len_(g("junction"))),
                ts(
                    builder.use("out"),
                    library.call("junction_build", builder.tuple(c, pth, builder.use("out_type"), g("junction"))),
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
            order_clause(library, builder.use("out"), c, pth, g("order"), builder.use("order_scope"), "Order by "),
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
                            builder.match_of(
                                library.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        library.g(c, "errs"),
                                        builder.use("lpath"),
                                        builder.field(builder.use("lb"), "type"),
                                    ),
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
                                            c,
                                            builder.use("lpath"),
                                            clause,
                                            " must be a non-optional integer, but the expression has type ",
                                            library.call("type_debug", builder.use("lt")),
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
            library.ret(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    library.func("select_build", ("tup", "select", "qctx", ("list", "str"), "res_count"), "built", select_build)

    # ---- select_body.rs

    def sb_named_source_build():
        c, pth, src = library.a(0), library.a(1), library.a(2)
        return [
            builder.let("out", tok()),
            builder.let(
                "fields",
                library.match(
                    builder.field(src, "source"),
                    "js",
                    [
                        (
                            "subsel",
                            library.block_value(
                                builder.let(
                                    "sb",
                                    library.call(
                                        "select_body_build_internal",
                                        builder.tuple(
                                            builder.use("js"),
                                            c,
                                            library.call("scope_new"),
                                            pp(pth, "From subselect"),
                                            library.variant("res_count", "many"),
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
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, c, builder.use("js"))),
                                    context_error(
                                        library,
                                        c,
                                        pp(pth, "From"),
                                        "No known table with id ",
                                        table_ref_debug(library, builder.use("js")),
                                    ),
                                    library.ret(library.empty_built()),
                                ),
                                builder.let("info", lookup_table(library, c, builder.use("js"))),
                                builder.let("tkey", builder.use("js")),
                                tid(builder.use("out"), library.g(builder.use("info"), "sql_name")),
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                ts(builder.use("out"), builder.field(builder.use("js"), "name")),
                                ts(builder.use("out"), "("),
                                func_args(c, pth, builder.use("out"), builder.field(builder.use("js"), "args")),
                                ts(builder.use("out"), ")"),
                                library.cond(
                                    library.eq(builder.field(builder.use("js"), "name"), library.s("rarray")),
                                    library.new_list(
                                        "bt",
                                        library.mk(
                                            "bt",
                                            entry(
                                                "binding",
                                                library.mk(
                                                    "binding",
                                                    entry("id", library.s("value")),
                                                    entry("table_id", library.s("")),
                                                ),
                                            ),
                                            entry("type", library.simple("i32")),
                                        ),
                                    ),
                                    library.new_list("bt"),
                                ),
                            ),
                        ),
                    ],
                ),
            ),
            alias_fields(builder.field(src, "alias"), builder.use("fields"), builder.use("out"), None, None),
        ]

    library.func(
        "sb_named_source_build", ("tup", "qctx", ("list", "str"), "sb_named_source"), "built", sb_named_source_build
    )

    def select_body_build_internal():
        q, c, inject, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3), library.a(4)

        def g(f):
            return library.g(q, "get_" + f)

        return [
            builder.let("src", library.call("sb_named_source_build", builder.tuple(c, pth, g("table")))),
            builder.let("scope", library.call("scope_clone", inject)),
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
                g("join"),
                "j",
                builder.let("jpath", pp(pth, "Join ", library.to_s(library.cv("ji")))),
                library.cset("ji", library.add(library.cv("ji"), library.int_(1))),
                builder.let("jo", tok()),
                ts(
                    builder.use("jo"),
                    library.match(
                        builder.field(builder.use("j"), "type"),
                        "_",
                        [(k, library.s(v)) for k, v in SB_JOIN_SQL.items()],
                    ),
                ),
                ts(builder.use("jo"), "join"),
                builder.let(
                    "jb",
                    library.call(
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
                                "onb", library.build(c, builder.use("jpath"), builder.use("scope"), builder.use("on"))
                            ),
                            ts(builder.use("jo"), builder.field(builder.use("onb"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("jo"))),
            ),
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
            where_clause(library, builder.use("out"), c, pth, g("where_"), builder.use("scope")),
            library.if_(
                library.lt(library.int_(0), library.len_(g("group"))),
                ts(builder.use("out"), "group by"),
                library.cell("gi", library.int_(0)),
                library.each(
                    g("group"),
                    "gx",
                    builder.let("gpath", pp(pth, "Group by clause ", library.to_s(library.cv("gi")))),
                    library.if_(library.lt(library.int_(0), library.cv("gi")), ts(builder.use("out"), ",")),
                    library.cset("gi", library.add(library.cv("gi"), library.int_(1))),
                    builder.let("gb", library.build(c, builder.use("gpath"), builder.use("scope"), builder.use("gx"))),
                    ts(builder.use("out"), builder.field(builder.use("gb"), "sql")),
                ),
            ),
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

    def table_scope(info, tkey, alias):
        """A scope of the table's fields (bound under `alias` when given)."""
        return builder.sequence(
            builder.let("scope", library.call("scope_new")),
            library.each(
                library.g(info, "fields"),
                "tf",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        library.mk(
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
                library.match(
                    builder.use("oc"),
                    "ocv",
                    [
                        ("do_nothing", library.some(("list", "field_ref"), library.new_list("field_ref"))),
                        ("do_nothing_on", library.some(("list", "field_ref"), builder.use("ocv"))),
                        (
                            "do_update",
                            library.some(("list", "field_ref"), builder.field(builder.use("ocv"), "conflict")),
                        ),
                    ],
                    library.none(("list", "field_ref")),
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
            builder.match_of(
                builder.use("conflict"),
                "cf",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        *conflict_target(library, c, pth, g, tfield),
                        builder.match_of(
                            builder.use("set"),
                            "st",
                            None,
                            ("some", builder.sequence(*conflict_update(library, c, pth, g, info))),
                            ("none", ts(builder.use("out"), "do nothing")),
                        ),
                    ),
                ),
            ),
        ]

    library.func(
        "insert_build",
        ("tup", "insert", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(library, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    def index_hint(q, out):
        return builder.match_of(
            library.g(q, "get_index_hint"),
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

    library.func(
        "update_build",
        ("tup", "update", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(library, lambda q: [index_hint(q, builder.use("out"))], partial(where_clause, library)),
    )

    library.func(
        "delete_build",
        ("tup", "delete", "qctx", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            library,
            lambda q: [index_hint(q, builder.use("out"))],
            lambda c, pth: [
                context_error(
                    library, c, pth, "SQLite doesn't support `delete ... using`, use a subquery in the `where`"
                )
            ],
            partial(where_clause, library),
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
    pusher(library, "select", "join", "join", "join")
    pusher(library, "select", "junction", "junction", "junction")
    setter(library, "select", "having", "having", "expr", lambda x: library.some("expr", x))
    setter(library, "select", "with", "with", "with", lambda x: library.some("with", x))
    pusher(library, "select_body", "join", "join", "sb_join")
    pusher(library, "select_body", "junction", "junctions", "junction")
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
        setter(library, obj, "index_hint", "index_hint", "index_hint", lambda x: library.some("index_hint", x))
    pusher(library, "update", "from", "from", "named_source")
    pusher(library, "delete", "using", "using", "named_source")
    setter(library, "delete", "with", "with", "with", lambda x: library.some("with", x))

    def table_source(t):
        return library.mk(
            "named_source",
            entry("alias", library.none("str")),
            entry("index_hint", library.none("index_hint")),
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
        lambda: [
            library.ret(
                new_select_body(
                    library.mk(
                        "sb_named_source",
                        entry("alias", library.none("str")),
                        entry(
                            "source", library.variant("sb_join_source", "table", library.g(builder.use("arg"), "id"))
                        ),
                    )
                )
            )
        ],
    )
    library.func(
        "new_select_body_from",
        "sb_named_source",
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
                    entry("index_hint", library.none("index_hint")),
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
                    entry("index_hint", library.none("index_hint")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.g(builder.use("arg"), "id")),
                    entry("where_", library.none("expr")),
                    entry("with", library.none("with")),
                )
            )
        ],
    )
    for kind in ["delete", "insert", "select", "select_body", "update"]:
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
        ("tup", "join_source", ("opt", "str"), ("opt", "index_hint")),
        "named_source",
        lambda: [
            library.ret(
                library.mk(
                    "named_source",
                    entry("alias", library.a(1)),
                    entry("index_hint", library.a(2)),
                    entry("source", library.a(0)),
                )
            )
        ],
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
    library.func(
        "join_source_subsel",
        "select",
        "join_source",
        lambda: [library.ret(library.variant("join_source", "subsel", builder.use("arg")))],
    )
    library.func(
        "join_source_func",
        ("tup", "str", ("list", "expr")),
        "join_source",
        lambda: [
            library.ret(
                library.variant(
                    "join_source",
                    "func",
                    library.mk("func_source", entry("name", library.a(0)), entry("args", library.a(1))),
                )
            )
        ],
    )
    library.func(
        "join_source_nested",
        ("tup", "named_source", ("list", "join")),
        "join_source",
        lambda: [
            library.ret(
                library.variant(
                    "join_source",
                    "nested_join",
                    library.mk("nested_join", entry("base", library.a(0)), entry("joins", library.a(1))),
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
        "sb_named_source",
        ("tup", "sb_join_source", ("opt", "str")),
        "sb_named_source",
        lambda: [
            library.ret(library.mk("sb_named_source", entry("alias", library.a(1)), entry("source", library.a(0))))
        ],
    )
    library.func(
        "sb_join_source_table",
        "table",
        "sb_join_source",
        lambda: [library.ret(library.variant("sb_join_source", "table", library.g(builder.use("arg"), "id")))],
    )
    library.func(
        "sb_join_source_table_id",
        "str",
        "sb_join_source",
        lambda: [library.ret(library.variant("sb_join_source", "table", builder.use("arg")))],
    )
    library.func(
        "sb_join_source_subsel",
        "select_body",
        "sb_join_source",
        lambda: [library.ret(library.variant("sb_join_source", "subsel", builder.use("arg")))],
    )
    library.func(
        "sb_join_source_func",
        ("tup", "str", ("list", "expr")),
        "sb_join_source",
        lambda: [
            library.ret(
                library.variant(
                    "sb_join_source",
                    "func",
                    library.mk("func_source", entry("name", library.a(0)), entry("args", library.a(1))),
                )
            )
        ],
    )
    library.func(
        "sb_join",
        ("tup", "join_type", "sb_named_source", ("opt", "expr")),
        "sb_join",
        lambda: [
            library.ret(
                library.mk(
                    "sb_join", entry("on", library.a(2)), entry("source", library.a(1)), entry("type", library.a(0))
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
                    entry("body_junctions", library.new_list("junction")),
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
    pusher(library, "cte", "body_junction", "body_junctions", "junction")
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
    from .sqlite_expr import BINARY_OPERATORS, LITERALS, ORDERS, PREFIX_OPERATORS
    from .sqlite_schema import USER_PRIMITIVES

    builder = library.builder

    def f(name):
        return builder.field(builder.use("F_" + name), "func")

    def t(name):
        return library.type_(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, f(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(library, f, t, group),
        *exports_schema(library, f, t, group, USER_PRIMITIVES, lambda: [entry("rowid_field", f("table_rowid_field"))]),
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
        *exports_ops(library, f, t, group, BINARY_OPERATORS, ORDERS, PREFIX_OPERATORS),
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
        *exports_select_body(library, f, t, group),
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
        *exports_tail(library, f, t, group),
        entry("index_hint_type", t("index_hint")),
        *exports_results(library, f, t, group),
    )
