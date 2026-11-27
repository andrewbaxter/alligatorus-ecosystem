"""good_ormning_sqlite.atz, query part: the statements of `sqlite/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`sqlite/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL text with `?N` parameters, the parameters (name and type, in placeholder
order) and the result columns."""

from functools import partial

from ..source_builder import entry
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
    exports_operators,
    exports_results,
    exports_schema,
    exports_select_body,
    exports_tail,
    exports_version,
    field_info_of,
    field_references,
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
SELECT_BODY_JOIN_SQL = {"inner": "inner", "left": "left", "right": "right", "full": "full outer", "cross": "cross"}
JUNCTIONS = [
    ("except", "except", "Except"),
    ("intersect", "intersect", "Intersect"),
    ("union", "union", "Union"),
    ("union_all", "union all", "UnionAll"),
]
RESULT_COUNTS = [("many", "Many"), ("maybe_one", "MaybeOne"), ("none", "None"), ("one", "One")]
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
    ("join", ("list", "select_body_join")),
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
    library.enum("res_count", [tag for tag, _ in RESULT_COUNTS])
    library.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    library.union("index_hint", [("indexed_by", "str"), ("not_indexed", None)])
    library.enum("join_type", JOIN_TYPES)
    library.record("function_source", [("name", "str"), ("args", ("list", "expr"))])
    library.record("nested_join", [("base", "named_source"), ("joins", ("list", "join"))])
    library.union(
        "join_source",
        [
            ("empty", None),
            ("func", "function_source"),
            ("nested_join", "nested_join"),
            ("subsel", "select"),
            ("table", "str"),
        ],
    )
    library.record(
        "named_source", [("alias", ("opt", "str")), ("index_hint", ("opt", "index_hint")), ("source", "join_source")]
    )
    library.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    library.union("select_body_join_source", [("func", "function_source"), ("subsel", "select_body"), ("table", "str")])
    library.record("select_body_named_source", [("alias", ("opt", "str")), ("source", "select_body_join_source")])
    library.record(
        "select_body_join", [("on", ("opt", "expr")), ("source", "select_body_named_source"), ("type", "join_type")]
    )
    library.enum("junction_op", [tag for tag, _, _ in JUNCTIONS])
    library.record("junction", [("body", "query_body"), ("op", "junction_op")])
    library.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    library.object(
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
    library.object(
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
    library.object(
        "select_body",
        [
            ("distinct", "bool"),
            ("group", ("list", "expr")),
            ("join", ("list", "select_body_join")),
            ("junctions", ("list", "junction")),
            ("limit", ("opt", "expr")),
            ("offset", ("opt", "expr")),
            ("order", ("list", "order_by")),
            ("returning", ("list", "returning")),
            ("table", "select_body_named_source"),
            ("where_", ("opt", "expr")),
        ],
        getter_prefix="get_",
    )
    library.object(
        "insert",
        [
            ("on_conflict", ("opt", "insert_conflict")),
            ("returning", ("list", "returning")),
            ("source", "insert_source"),
            ("table", "str"),
        ],
        getter_prefix="get_",
    )
    library.object(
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
    library.object(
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

    for tag, _ in RESULT_COUNTS:
        library.function(
            "res_count_" + tag,
            "()",
            "res_count",
            lambda tag=tag: [library.return_value(library.variant("res_count", tag))],
        )
    library.function(
        "res_count_debug",
        "res_count",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(debug)) for tag, debug in RESULT_COUNTS])
            )
        ],
    )
    for tag in JOIN_TYPES:
        library.function(
            "join_type_" + tag,
            "()",
            "join_type",
            lambda tag=tag: [library.return_value(library.variant("join_type", tag))],
        )
    for tag, _, _ in JUNCTIONS:
        library.function(
            "junction_op_" + tag,
            "()",
            "junction_op",
            lambda tag=tag: [library.return_value(library.variant("junction_op", tag))],
        )
    library.function(
        "junction_op_debug",
        "junction_op",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(debug)) for tag, _, debug in JUNCTIONS])
            )
        ],
    )
    for tag in CONFLICTS:
        library.function(
            "insert_conflict_" + tag,
            "()",
            "insert_conflict",
            lambda tag=tag: [library.return_value(library.variant("insert_conflict", tag))],
        )
    library.function(
        "index_hint_indexed_by",
        "str",
        "index_hint",
        lambda: [library.return_value(library.variant("index_hint", "indexed_by", builder.use("arg")))],
    )
    library.function(
        "index_hint_not_indexed",
        "()",
        "index_hint",
        lambda: [library.return_value(library.variant("index_hint", "not_indexed"))],
    )

    new_tokens, tokens_push, tokens_push_identifier, text, path_push, built = (
        library.new_tokens,
        library.tokens_push,
        library.tokens_push_identifier,
        library.text,
        library.path_push,
        library.built,
    )

    def field_ref_debug(reference):
        return library.field_ref_debug(reference)

    def optional_binding_type(binding_type):
        return library.make_record(
            "binding_type",
            entry("binding", builder.field(binding_type, "binding")),
            entry("type", library.with_flag(builder.field(binding_type, "type"), "opt", library.true())),
        )

    # ---- shared clause builders (utils.rs)

    returning_values_arguments = (
        "tup",
        "query_context",
        ("list", "str"),
        "scope",
        "tokens",
        ("list", "returning"),
        "res_count",
    )
    library.function(
        "returning_values_build",
        returning_values_arguments,
        ("list", "binding_type"),
        lambda: returning_values(library),
    )
    library.function(
        "returning_build",
        returning_values_arguments,
        ("list", "binding_type"),
        lambda: [
            library.if_(
                library.less(library.int_(0), library.length(library.argument_element(4))),
                tokens_push(library.argument_element(3), "returning"),
            ),
            library.return_value(
                library.call("returning_values_build", builder.tuple(*[library.argument_element(i) for i in range(6)]))
            ),
        ],
    )

    library.function(
        "set_build",
        ("tup", "query_context", ("list", "str"), "scope", "tokens", ("list", "set_pair")),
        None,
        lambda: [
            tokens_push(library.argument_element(3), "set"),
            library.cell("i", library.int_(0)),
            library.each(
                library.argument_element(4),
                "set_pair",
                builder.let(
                    "set_path",
                    path_push(library.argument_element(1), "Set field ", library.to_string(library.cell_value("i"))),
                ),
                library.if_(
                    library.less(library.int_(0), library.cell_value("i")),
                    tokens_push(library.argument_element(3), ","),
                ),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
                builder.match_of(
                    field_info_of(
                        library, library.argument_element(0), builder.field(builder.use("set_pair"), "field")
                    ),
                    "field_info",
                    None,
                    (
                        "none",
                        context_error(
                            library,
                            library.argument_element(0),
                            builder.use("set_path"),
                            "Set field ",
                            field_ref_debug(builder.field(builder.use("set_pair"), "field")),
                            " is not known",
                        ),
                    ),
                    (
                        "some",
                        builder.sequence(
                            tokens_push_identifier(
                                library.argument_element(3), builder.field(builder.use("field_info"), "sql_name")
                            ),
                            tokens_push(library.argument_element(3), "="),
                            builder.let(
                                "value_built",
                                library.build(
                                    library.argument_element(0),
                                    builder.use("set_path"),
                                    library.argument_element(2),
                                    builder.field(builder.use("set_pair"), "value"),
                                ),
                            ),
                            library.call(
                                "check_assignable",
                                builder.tuple(
                                    library.accessor(library.argument_element(0), "errs"),
                                    builder.use("set_path"),
                                    builder.field(builder.use("field_info"), "type"),
                                    builder.field(builder.use("value_built"), "type"),
                                    library.some("expr", builder.field(builder.use("set_pair"), "value")),
                                ),
                            ),
                            tokens_push(library.argument_element(3), builder.field(builder.use("value_built"), "sql")),
                        ),
                    ),
                ),
            ),
        ],
    )

    def junction_sql(operator):
        return library.match(operator, "_", [(tag, library.string(sql)) for tag, sql, _ in JUNCTIONS])

    def with_build():
        context, path, with_clause = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
        )
        return [
            builder.let("out", new_tokens()),
            tokens_push(builder.use("out"), "with"),
            library.if_(builder.field(with_clause, "recursive"), tokens_push(builder.use("out"), "recursive")),
            library.cell("cte_index", library.int_(0)),
            library.each(
                builder.field(with_clause, "ctes"),
                "cte",
                library.if_(
                    library.less(library.int_(0), library.cell_value("cte_index")), tokens_push(builder.use("out"), ",")
                ),
                builder.let("cte_path", path_push(path, "CTE ", library.to_string(library.cell_value("cte_index")))),
                library.cell_set("cte_index", library.add(library.cell_value("cte_index"), library.int_(1))),
                builder.let("columns", library.accessor(builder.use("cte"), "columns")),
                builder.let("cte_table_id", library.accessor(builder.use("cte"), "table_id")),
                tokens_push_identifier(builder.use("out"), builder.use("cte_table_id")),
                tokens_push(builder.use("out"), "("),
                library.cell("column_count", library.int_(0)),
                library.each(
                    builder.use("columns"),
                    "column",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("column_count")),
                        tokens_push(builder.use("out"), ","),
                    ),
                    library.cell_set("column_count", library.add(library.cell_value("column_count"), library.int_(1))),
                    tokens_push_identifier(builder.use("out"), builder.field(builder.use("column"), "sql_name")),
                ),
                tokens_push(builder.use("out"), ")"),
                tokens_push(builder.use("out"), "as"),
                tokens_push(builder.use("out"), "("),
                library.if_(
                    builder.field(with_clause, "recursive"),
                    builder.let("saved_errors", library.accessor(context, "errs")),
                    library.call_method(context, "set_errs", library.call("errs_new")),
                    builder.let(
                        "first",
                        library.call(
                            "query_body_build",
                            builder.tuple(
                                library.accessor(builder.use("cte"), "body"),
                                context,
                                builder.use("cte_path"),
                                library.variant("res_count", "many"),
                            ),
                        ),
                    ),
                    library.call_method(context, "set_errs", builder.use("saved_errors")),
                    builder.let("recursive_fields", library.new_list("field_info")),
                    library.range_(
                        library.length(builder.use("columns")),
                        "column_index",
                        builder.let("column", library.get(builder.use("columns"), builder.use("column_index"))),
                        builder.match_of(
                            builder.field(builder.use("column"), "type"),
                            "wanted_type",
                            None,
                            (
                                "some",
                                library.push(
                                    builder.use("recursive_fields"),
                                    library.make_record(
                                        "field_info",
                                        entry("field_id", builder.field(builder.use("column"), "field_id")),
                                        entry("sql_name", builder.field(builder.use("column"), "sql_name")),
                                        entry("type", builder.use("wanted_type")),
                                    ),
                                ),
                            ),
                            (
                                "none",
                                library.if_(
                                    library.less(
                                        builder.use("column_index"),
                                        library.length(builder.field(builder.use("first"), "type")),
                                    ),
                                    library.push(
                                        builder.use("recursive_fields"),
                                        library.make_record(
                                            "field_info",
                                            entry("field_id", builder.field(builder.use("column"), "field_id")),
                                            entry("sql_name", builder.field(builder.use("column"), "sql_name")),
                                            entry(
                                                "type",
                                                builder.field(
                                                    library.get(
                                                        builder.field(builder.use("first"), "type"),
                                                        builder.use("column_index"),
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
                        library.accessor(context, "tables"),
                        "put",
                        builder.tuple(
                            builder.use("cte_table_id"),
                            library.new(
                                "table_info",
                                entry("sql_name", builder.use("cte_table_id")),
                                entry("fields", builder.use("recursive_fields")),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "body_built",
                    library.call(
                        "query_body_build",
                        builder.tuple(
                            library.accessor(builder.use("cte"), "body"),
                            context,
                            builder.use("cte_path"),
                            library.variant("res_count", "many"),
                        ),
                    ),
                ),
                library.if_(
                    library.not_(
                        library.equal(
                            library.length(builder.field(builder.use("body_built"), "type")),
                            library.length(builder.use("columns")),
                        )
                    ),
                    context_error(
                        library,
                        context,
                        builder.use("cte_path"),
                        "Select returns ",
                        library.to_string(library.length(builder.field(builder.use("body_built"), "type"))),
                        " columns but the CTE needs exactly ",
                        library.to_string(library.length(builder.use("columns"))),
                        " columns",
                    ),
                ),
                builder.let("fields", library.new_list("field_info")),
                builder.let("column_types", library.new_list("type")),
                library.range_(
                    library.length(builder.use("columns")),
                    "column_index",
                    builder.let("column", library.get(builder.use("columns"), builder.use("column_index"))),
                    builder.let(
                        "has_body_type",
                        library.less(
                            builder.use("column_index"),
                            library.length(builder.field(builder.use("body_built"), "type")),
                        ),
                    ),
                    builder.let(
                        "column_type",
                        library.match(
                            builder.field(builder.use("column"), "type"),
                            "wanted_type",
                            [
                                (
                                    "some",
                                    library.block_value(
                                        library.if_(
                                            builder.use("has_body_type"),
                                            library.call(
                                                "check_assignable",
                                                builder.tuple(
                                                    library.accessor(context, "errs"),
                                                    path_push(
                                                        builder.use("cte_path"),
                                                        "Select return ",
                                                        library.to_string(builder.use("column_index")),
                                                    ),
                                                    builder.use("wanted_type"),
                                                    library.one_binding_type(
                                                        builder.field(
                                                            library.get(
                                                                builder.field(builder.use("body_built"), "type"),
                                                                builder.use("column_index"),
                                                            ),
                                                            "type",
                                                        )
                                                    ),
                                                    library.none("expr"),
                                                ),
                                            ),
                                        ),
                                        library.some("type", builder.use("wanted_type")),
                                    ),
                                ),
                                (
                                    "none",
                                    library.if_value(
                                        builder.use("has_body_type"),
                                        library.some(
                                            "type",
                                            builder.field(
                                                library.get(
                                                    builder.field(builder.use("body_built"), "type"),
                                                    builder.use("column_index"),
                                                ),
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
                        builder.use("column_type"),
                        "known_type",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            builder.sequence(
                                library.push(builder.use("column_types"), builder.use("known_type")),
                                library.push(
                                    builder.use("fields"),
                                    library.make_record(
                                        "field_info",
                                        entry("field_id", builder.field(builder.use("column"), "field_id")),
                                        entry("sql_name", builder.field(builder.use("column"), "sql_name")),
                                        entry("type", builder.use("known_type")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    library.accessor(context, "tables"),
                    "put",
                    builder.tuple(
                        builder.use("cte_table_id"),
                        library.new(
                            "table_info",
                            entry("sql_name", builder.use("cte_table_id")),
                            entry("fields", builder.use("fields")),
                        ),
                    ),
                ),
                tokens_push(builder.use("out"), builder.field(builder.use("body_built"), "sql")),
                library.cell("junction_index", library.int_(0)),
                library.each(
                    library.accessor(builder.use("cte"), "body_junctions"),
                    "junction",
                    builder.let(
                        "junction_path",
                        path_push(
                            builder.use("cte_path"),
                            "Junction clause ",
                            library.to_string(library.cell_value("junction_index")),
                            " - ",
                            library.call("junction_op_debug", builder.field(builder.use("junction"), "op")),
                        ),
                    ),
                    library.cell_set(
                        "junction_index", library.add(library.cell_value("junction_index"), library.int_(1))
                    ),
                    tokens_push(builder.use("out"), junction_sql(builder.field(builder.use("junction"), "op"))),
                    builder.let(
                        "junction_built",
                        library.call(
                            "query_body_build",
                            builder.tuple(
                                builder.field(builder.use("junction"), "body"),
                                context,
                                builder.use("junction_path"),
                                library.variant("res_count", "many"),
                            ),
                        ),
                    ),
                    library.if_else(
                        library.not_(
                            library.equal(
                                library.length(builder.field(builder.use("junction_built"), "type")),
                                library.length(builder.use("columns")),
                            )
                        ),
                        [
                            context_error(
                                library,
                                context,
                                builder.use("junction_path"),
                                "Select returns ",
                                library.to_string(library.length(builder.field(builder.use("junction_built"), "type"))),
                                " columns but the CTE needs exactly ",
                                library.to_string(library.length(builder.use("columns"))),
                                " columns",
                            )
                        ],
                        [
                            library.range_(
                                library.length(builder.field(builder.use("junction_built"), "type")),
                                "return_index",
                                library.if_(
                                    library.less(
                                        builder.use("return_index"), library.length(builder.use("column_types"))
                                    ),
                                    library.call(
                                        "check_assignable",
                                        builder.tuple(
                                            library.accessor(context, "errs"),
                                            path_push(
                                                builder.use("junction_path"),
                                                "Select return ",
                                                library.to_string(builder.use("return_index")),
                                            ),
                                            library.get(builder.use("column_types"), builder.use("return_index")),
                                            library.one_binding_type(
                                                builder.field(
                                                    library.get(
                                                        builder.field(builder.use("junction_built"), "type"),
                                                        builder.use("return_index"),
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
                    tokens_push(builder.use("out"), builder.field(builder.use("junction_built"), "sql")),
                ),
                tokens_push(builder.use("out"), ")"),
            ),
            library.return_value(text(builder.use("out"))),
        ]

    library.function("with_build", ("tup", "query_context", ("list", "str"), "with"), "str", with_build)

    def junction_build():
        context, path, base, junctions = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )
        return [
            builder.let("out", new_tokens()),
            library.cell("junction_index", library.int_(0)),
            library.each(
                junctions,
                "junction",
                builder.module_builder.labeled(
                    "junction_iteration",
                    builder.sequence(
                        builder.let(
                            "junction_path",
                            path_push(
                                path,
                                "Junction clause ",
                                library.to_string(library.cell_value("junction_index")),
                                " - ",
                                library.call("junction_op_debug", builder.field(builder.use("junction"), "op")),
                            ),
                        ),
                        library.cell_set(
                            "junction_index", library.add(library.cell_value("junction_index"), library.int_(1))
                        ),
                        tokens_push(builder.use("out"), junction_sql(builder.field(builder.use("junction"), "op"))),
                        builder.let(
                            "junction_built",
                            library.call(
                                "query_body_build",
                                builder.tuple(
                                    builder.field(builder.use("junction"), "body"),
                                    context,
                                    builder.use("junction_path"),
                                    library.variant("res_count", "many"),
                                ),
                            ),
                        ),
                        library.if_(
                            library.not_(
                                library.equal(
                                    library.length(builder.field(builder.use("junction_built"), "type")),
                                    library.length(base),
                                )
                            ),
                            context_error(
                                library,
                                context,
                                builder.use("junction_path"),
                                "Select returns ",
                                library.to_string(library.length(builder.field(builder.use("junction_built"), "type"))),
                                " columns but the base select has ",
                                library.to_string(library.length(base)),
                                " columns and these must match exactly",
                            ),
                            builder.module_builder.return_label("junction_iteration"),
                        ),
                        library.range_(
                            library.length(builder.field(builder.use("junction_built"), "type")),
                            "return_index",
                            library.call(
                                "check_assignable",
                                builder.tuple(
                                    library.accessor(context, "errs"),
                                    path_push(
                                        builder.use("junction_path"),
                                        "Select return ",
                                        library.to_string(builder.use("return_index")),
                                    ),
                                    builder.field(library.get(base, builder.use("return_index")), "type"),
                                    library.one_binding_type(
                                        builder.field(
                                            library.get(
                                                builder.field(builder.use("junction_built"), "type"),
                                                builder.use("return_index"),
                                            ),
                                            "type",
                                        )
                                    ),
                                    library.none("expr"),
                                ),
                            ),
                        ),
                        tokens_push(builder.use("out"), builder.field(builder.use("junction_built"), "sql")),
                    ),
                ),
            ),
            library.return_value(text(builder.use("out"))),
        ]

    library.function(
        "junction_build",
        ("tup", "query_context", ("list", "str"), ("list", "binding_type"), ("list", "junction")),
        "str",
        junction_build,
    )

    # ---- select.rs

    def add_join_fields(fields_list, join_type, new_fields):
        """The crate's per-join-type scope update: `fields_list` is a list of binding types being extended (nested
        joins) — given as statements over the list."""
        return library.match(
            join_type,
            "_",
            [
                ("inner", library.each(new_fields, "new_field", library.push(fields_list, builder.use("new_field")))),
                ("cross", library.each(new_fields, "new_field", library.push(fields_list, builder.use("new_field")))),
                (
                    "left",
                    library.each(
                        new_fields,
                        "new_field",
                        library.push(fields_list, optional_binding_type(builder.use("new_field"))),
                    ),
                ),
                (
                    "right",
                    builder.sequence(
                        library.range_(
                            library.length(fields_list),
                            "field_index",
                            library.list_set(
                                fields_list,
                                builder.use("field_index"),
                                optional_binding_type(library.get(fields_list, builder.use("field_index"))),
                            ),
                        ),
                        library.each(new_fields, "new_field", library.push(fields_list, builder.use("new_field"))),
                    ),
                ),
                (
                    "full",
                    builder.sequence(
                        library.range_(
                            library.length(fields_list),
                            "field_index",
                            library.list_set(
                                fields_list,
                                builder.use("field_index"),
                                optional_binding_type(library.get(fields_list, builder.use("field_index"))),
                            ),
                        ),
                        library.each(
                            new_fields,
                            "new_field",
                            library.push(fields_list, optional_binding_type(builder.use("new_field"))),
                        ),
                    ),
                ),
            ],
        )

    # The crate's per-join-type scope update (`select.rs`/`select_body.rs` `match je.type_`).
    def join_scope_add():
        scope, join_type, new_fields = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
        )

        def put(binding_type):
            return library.call(
                "scope_put",
                builder.tuple(scope, builder.field(binding_type, "binding"), builder.field(binding_type, "type")),
            )

        return [
            library.match(
                join_type,
                "_",
                [
                    ("inner", library.each(new_fields, "new_field", put(builder.use("new_field")))),
                    ("cross", library.each(new_fields, "new_field", put(builder.use("new_field")))),
                    (
                        "left",
                        library.each(new_fields, "new_field", put(optional_binding_type(builder.use("new_field")))),
                    ),
                    (
                        "right",
                        builder.sequence(
                            library.call("scope_option_all", scope),
                            library.each(new_fields, "new_field", put(builder.use("new_field"))),
                        ),
                    ),
                    (
                        "full",
                        builder.sequence(
                            library.call("scope_option_all", scope),
                            library.each(new_fields, "new_field", put(optional_binding_type(builder.use("new_field")))),
                        ),
                    ),
                ],
            )
        ]

    library.function("join_scope_add", ("tup", "scope", "join_type", ("list", "binding_type")), None, join_scope_add)

    def join_sql(join_type):
        return library.match(join_type, "_", [(join_type, library.string(sql)) for join_type, sql in JOIN_SQL.items()])

    def function_arguments(context, path, out, arguments):
        return builder.sequence(
            library.cell("argument_index", library.int_(0)),
            library.each(
                arguments,
                "argument",
                library.if_(library.less(library.int_(0), library.cell_value("argument_index")), tokens_push(out, ",")),
                builder.let(
                    "argument_built",
                    library.build(
                        context,
                        path_push(path, "Arg ", library.to_string(library.cell_value("argument_index"))),
                        library.call("scope_new"),
                        builder.use("argument"),
                    ),
                ),
                library.cell_set("argument_index", library.add(library.cell_value("argument_index"), library.int_(1))),
                tokens_push(out, builder.field(builder.use("argument_built"), "sql")),
            ),
        )

    def alias_fields(source_alias, fields, out, is_table, table_key):
        """Applies a source alias: `as "a"`, aliases a table, and rebinds the fields under the alias."""
        return builder.match_of(
            source_alias,
            "alias",
            None,
            ("none", library.return_value(built(fields, text(out)))),
            (
                "some",
                builder.sequence(
                    tokens_push(out, "as"),
                    tokens_push_identifier(out, builder.use("alias")),
                    *(
                        [
                            library.if_(
                                is_table,
                                builder.call_method(
                                    library.accessor(library.argument_element(0), "table_aliases"),
                                    "put",
                                    builder.tuple(builder.use("alias"), table_key),
                                ),
                            )
                        ]
                        if is_table is not None
                        else []
                    ),
                    builder.let("aliased", library.new_list("binding_type")),
                    library.each(
                        fields,
                        "original_field",
                        library.push(
                            builder.use("aliased"),
                            library.make_record(
                                "binding_type",
                                entry(
                                    "binding",
                                    library.make_record(
                                        "binding",
                                        entry("id", builder.field(builder.use("original_field"), "binding", "id")),
                                        entry("table_id", builder.use("alias")),
                                    ),
                                ),
                                entry("type", builder.field(builder.use("original_field"), "type")),
                            ),
                        ),
                    ),
                    library.return_value(built(builder.use("aliased"), text(out))),
                ),
            ),
        )

    def named_source_build():
        context, path, source = library.argument_element(0), library.argument_element(1), library.argument_element(2)
        return [
            builder.let("out", new_tokens()),
            builder.let("is_table", library.is_tag(builder.field(source, "source"), ["table"])),
            builder.let(
                "table_key",
                library.match(
                    builder.field(source, "source"),
                    "table_id",
                    [("table", builder.use("table_id"))],
                    library.string(""),
                ),
            ),
            builder.let(
                "fields",
                library.match(
                    builder.field(source, "source"),
                    "join_source",
                    [
                        (
                            "subsel",
                            library.block_value(
                                builder.let(
                                    "subselect_built",
                                    library.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("join_source"),
                                            context,
                                            path_push(path, "From subselect"),
                                            library.variant("res_count", "many"),
                                        ),
                                    ),
                                ),
                                tokens_push(builder.use("out"), "("),
                                tokens_push(builder.use("out"), builder.field(builder.use("subselect_built"), "sql")),
                                tokens_push(builder.use("out"), ")"),
                                builder.field(builder.use("subselect_built"), "type"),
                            ),
                        ),
                        (
                            "table",
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, context, builder.use("join_source"))),
                                    context_error(
                                        library,
                                        context,
                                        path_push(path, "From"),
                                        "No table with id ",
                                        table_ref_debug(library, builder.use("join_source")),
                                        " in version",
                                    ),
                                    library.return_value(library.empty_built()),
                                ),
                                builder.let("info", lookup_table(library, context, builder.use("join_source"))),
                                tokens_push_identifier(
                                    builder.use("out"), library.accessor(builder.use("info"), "sql_name")
                                ),
                                builder.match_of(
                                    builder.field(source, "index_hint"),
                                    "index_hint",
                                    builder.sequence(),
                                    (
                                        "some",
                                        builder.match_of(
                                            builder.use("index_hint"),
                                            "index_name",
                                            None,
                                            (
                                                "indexed_by",
                                                builder.sequence(
                                                    tokens_push(builder.use("out"), "indexed by"),
                                                    tokens_push_identifier(
                                                        builder.use("out"), builder.use("index_name")
                                                    ),
                                                ),
                                            ),
                                            ("not_indexed", tokens_push(builder.use("out"), "not indexed")),
                                        ),
                                    ),
                                ),
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                builder.let("function_name", builder.field(builder.use("join_source"), "name")),
                                library.if_else(
                                    library.equal(
                                        builder.use("function_name"), library.string("__good_ormning_rarray")
                                    ),
                                    [
                                        function_arguments(
                                            context,
                                            path,
                                            builder.use("out"),
                                            builder.field(builder.use("join_source"), "args"),
                                        )
                                    ],
                                    [
                                        tokens_push(builder.use("out"), builder.use("function_name")),
                                        tokens_push(builder.use("out"), "("),
                                        function_arguments(
                                            context,
                                            path,
                                            builder.use("out"),
                                            builder.field(builder.use("join_source"), "args"),
                                        ),
                                        tokens_push(builder.use("out"), ")"),
                                    ],
                                ),
                                library.if_value(
                                    library.or_(
                                        library.equal(builder.use("function_name"), library.string("rarray")),
                                        library.equal(
                                            builder.use("function_name"), library.string("__good_ormning_rarray")
                                        ),
                                    ),
                                    library.block_value(
                                        builder.let(
                                            "value_type",
                                            library.if_value(
                                                library.less(
                                                    library.int_(0),
                                                    library.length(builder.field(builder.use("join_source"), "args")),
                                                ),
                                                library.match(
                                                    library.accessor(
                                                        library.get(
                                                            builder.field(builder.use("join_source"), "args"),
                                                            library.int_(0),
                                                        ),
                                                        "view",
                                                    ),
                                                    "parameter",
                                                    [
                                                        (
                                                            "param",
                                                            library.some(
                                                                "type",
                                                                library.with_flag(
                                                                    builder.field(builder.use("parameter"), "type"),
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
                                            builder.use("value_type"),
                                            "known_value_type",
                                            None,
                                            (
                                                "none",
                                                builder.sequence(
                                                    context_error(
                                                        library,
                                                        context,
                                                        path_push(path, "From"),
                                                        "rarray requires a single array parameter argument",
                                                    ),
                                                    library.return_value(library.empty_built()),
                                                ),
                                            ),
                                            ("some", builder.sequence()),
                                        ),
                                        library.new_list(
                                            "binding_type",
                                            library.make_record(
                                                "binding_type",
                                                entry(
                                                    "binding",
                                                    library.make_record(
                                                        "binding",
                                                        entry("id", library.string("value")),
                                                        entry("table_id", library.string("")),
                                                    ),
                                                ),
                                                entry("type", library.unwrap(builder.use("value_type"), "rarray type")),
                                            ),
                                        ),
                                    ),
                                    library.block_value(
                                        context_error(
                                            library,
                                            context,
                                            path_push(path, "From"),
                                            "Unsupported table function ",
                                            builder.use("function_name"),
                                            ", its output columns aren't known (supported: rarray)",
                                        ),
                                        library.new_list("binding_type"),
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
                                        builder.tuple(context, path, builder.field(builder.use("join_source"), "base")),
                                    ),
                                ),
                                builder.let("nested_fields", library.new_list("binding_type")),
                                library.each(
                                    builder.field(builder.use("base"), "type"),
                                    "base_field",
                                    library.push(builder.use("nested_fields"), builder.use("base_field")),
                                ),
                                builder.let("inner", new_tokens()),
                                tokens_push(builder.use("inner"), builder.field(builder.use("base"), "sql")),
                                library.cell("join_index", library.int_(0)),
                                library.each(
                                    builder.field(builder.use("join_source"), "joins"),
                                    "join",
                                    builder.let(
                                        "join_path",
                                        path_push(
                                            path, "Nested join ", library.to_string(library.cell_value("join_index"))
                                        ),
                                    ),
                                    library.cell_set(
                                        "join_index", library.add(library.cell_value("join_index"), library.int_(1))
                                    ),
                                    tokens_push(
                                        builder.use("inner"), join_sql(builder.field(builder.use("join"), "type"))
                                    ),
                                    builder.let(
                                        "join_built",
                                        library.call(
                                            "named_source_build",
                                            builder.tuple(
                                                context,
                                                builder.use("join_path"),
                                                builder.field(builder.use("join"), "source"),
                                            ),
                                        ),
                                    ),
                                    tokens_push(builder.use("inner"), builder.field(builder.use("join_built"), "sql")),
                                    add_join_fields(
                                        builder.use("nested_fields"),
                                        builder.field(builder.use("join"), "type"),
                                        builder.field(builder.use("join_built"), "type"),
                                    ),
                                    builder.match_of(
                                        builder.field(builder.use("join"), "on"),
                                        "on",
                                        builder.sequence(),
                                        (
                                            "some",
                                            builder.sequence(
                                                tokens_push(builder.use("inner"), "on"),
                                                builder.let("join_scope", library.call("scope_new")),
                                                library.each(
                                                    builder.use("nested_fields"),
                                                    "scope_field",
                                                    library.call(
                                                        "scope_put",
                                                        builder.tuple(
                                                            builder.use("join_scope"),
                                                            builder.field(builder.use("scope_field"), "binding"),
                                                            builder.field(builder.use("scope_field"), "type"),
                                                        ),
                                                    ),
                                                ),
                                                builder.let(
                                                    "on_built",
                                                    library.build(
                                                        context,
                                                        path_push(builder.use("join_path"), "On"),
                                                        builder.use("join_scope"),
                                                        builder.use("on"),
                                                    ),
                                                ),
                                                tokens_push(
                                                    builder.use("inner"), builder.field(builder.use("on_built"), "sql")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                tokens_push(builder.use("out"), "("),
                                tokens_push(builder.use("out"), text(builder.use("inner"))),
                                tokens_push(builder.use("out"), ")"),
                                builder.use("nested_fields"),
                            ),
                        ),
                        ("empty", library.new_list("binding_type")),
                    ],
                ),
            ),
            alias_fields(
                builder.field(source, "alias"),
                builder.use("fields"),
                builder.use("out"),
                builder.use("is_table"),
                builder.use("table_key"),
            ),
        ]

    library.function(
        "named_source_build", ("tup", "query_context", ("list", "str"), "named_source"), "built", named_source_build
    )

    def select_build():
        query, context, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )

        def query_get(field):
            return library.accessor(query, "get_" + field)

        return [
            builder.let("scope", library.call("scope_new")),
            builder.let("out", new_tokens()),
            builder.match_of(
                query_get("with"),
                "with_clause",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        builder.use("out"),
                        library.call("with_build", builder.tuple(context, path, builder.use("with_clause"))),
                    ),
                ),
            ),
            tokens_push(builder.use("out"), "select"),
            library.if_(query_get("distinct"), tokens_push(builder.use("out"), "distinct")),
            library.if_(
                library.equal(library.length(query_get("returning")), library.int_(0)),
                context_error(library, context, path, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let(
                "from_built", library.call("named_source_build", builder.tuple(context, path, query_get("table")))
            ),
            library.each(
                builder.field(builder.use("from_built"), "type"),
                "from_field",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("from_field"), "binding"),
                        builder.field(builder.use("from_field"), "type"),
                    ),
                ),
            ),
            builder.let("join_sqls", library.new_list("str")),
            library.cell("join_index", library.int_(0)),
            library.each(
                query_get("join"),
                "join",
                builder.let("join_path", path_push(path, "Join ", library.to_string(library.cell_value("join_index")))),
                library.cell_set("join_index", library.add(library.cell_value("join_index"), library.int_(1))),
                builder.let("join_tokens", new_tokens()),
                tokens_push(builder.use("join_tokens"), join_sql(builder.field(builder.use("join"), "type"))),
                builder.let(
                    "join_built",
                    library.call(
                        "named_source_build",
                        builder.tuple(context, builder.use("join_path"), builder.field(builder.use("join"), "source")),
                    ),
                ),
                tokens_push(builder.use("join_tokens"), builder.field(builder.use("join_built"), "sql")),
                library.call(
                    "join_scope_add",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("join"), "type"),
                        builder.field(builder.use("join_built"), "type"),
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("join"), "on"),
                    "on",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("join_tokens"), "on"),
                            builder.let(
                                "on_built",
                                library.build(
                                    context,
                                    path_push(builder.use("join_path"), "On"),
                                    builder.use("scope"),
                                    builder.use("on"),
                                ),
                            ),
                            library.call(
                                "check_bool",
                                builder.tuple(
                                    context, builder.use("join_path"), builder.field(builder.use("on_built"), "type")
                                ),
                            ),
                            tokens_push(builder.use("join_tokens"), builder.field(builder.use("on_built"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("join_tokens"))),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_values_build",
                    builder.tuple(
                        context, path, builder.use("scope"), builder.use("out"), query_get("returning"), result_count
                    ),
                ),
            ),
            library.if_(
                library.not_(library.is_tag(builder.field(query_get("table"), "source"), ["empty"])),
                tokens_push(builder.use("out"), "from"),
                tokens_push(builder.use("out"), builder.field(builder.use("from_built"), "sql")),
                library.each(
                    builder.use("join_sqls"), "join_sql", tokens_push(builder.use("out"), builder.use("join_sql"))
                ),
            ),
            where_clause(library, builder.use("out"), context, path, query_get("where_"), builder.use("scope")),
            library.if_(
                library.less(library.int_(0), library.length(query_get("group"))),
                tokens_push(builder.use("out"), "group by"),
                library.cell("group_index", library.int_(0)),
                library.each(
                    query_get("group"),
                    "group_expression",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("group_index")),
                        tokens_push(builder.use("out"), ","),
                    ),
                    builder.let(
                        "group_built",
                        library.build(
                            context,
                            path_push(path, "Group by ", library.to_string(library.cell_value("group_index"))),
                            builder.use("scope"),
                            builder.use("group_expression"),
                        ),
                    ),
                    library.cell_set("group_index", library.add(library.cell_value("group_index"), library.int_(1))),
                    tokens_push(builder.use("out"), builder.field(builder.use("group_built"), "sql")),
                ),
            ),
            builder.match_of(
                query_get("having"),
                "having",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        tokens_push(builder.use("out"), "having"),
                        builder.let("having_path", path_push(path, "Having")),
                        builder.let(
                            "having_built",
                            library.build(
                                context, builder.use("having_path"), builder.use("scope"), builder.use("having")
                            ),
                        ),
                        library.call(
                            "check_bool",
                            builder.tuple(
                                context, builder.use("having_path"), builder.field(builder.use("having_built"), "type")
                            ),
                        ),
                        tokens_push(builder.use("out"), builder.field(builder.use("having_built"), "sql")),
                    ),
                ),
            ),
            library.if_(
                library.less(library.int_(0), library.length(query_get("junction"))),
                tokens_push(
                    builder.use("out"),
                    library.call(
                        "junction_build", builder.tuple(context, path, builder.use("out_type"), query_get("junction"))
                    ),
                ),
            ),
            builder.let("order_scope", library.call("scope_clone", builder.use("scope"))),
            library.each(
                builder.use("out_type"),
                "output_column",
                library.if_(
                    library.not_(
                        library.equal(builder.field(builder.use("output_column"), "binding", "id"), library.string(""))
                    ),
                    library.call(
                        "scope_put",
                        builder.tuple(
                            builder.use("order_scope"),
                            library.make_record(
                                "binding",
                                entry("id", builder.field(builder.use("output_column"), "binding", "id")),
                                entry("table_id", library.string("")),
                            ),
                            builder.field(builder.use("output_column"), "type"),
                        ),
                    ),
                ),
            ),
            order_clause(
                library, builder.use("out"), context, path, query_get("order"), builder.use("order_scope"), "Order by "
            ),
            *[
                builder.match_of(
                    query_get(clause),
                    "clause_value",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("out"), clause),
                            builder.let("clause_path", path_push(path, clause)),
                            builder.let(
                                "clause_built",
                                library.build(
                                    context,
                                    builder.use("clause_path"),
                                    builder.use("scope"),
                                    builder.use("clause_value"),
                                ),
                            ),
                            builder.match_of(
                                library.call(
                                    "assert_scalar",
                                    builder.tuple(
                                        library.accessor(context, "errs"),
                                        builder.use("clause_path"),
                                        builder.field(builder.use("clause_built"), "type"),
                                    ),
                                ),
                                "clause_type",
                                builder.sequence(),
                                (
                                    "some",
                                    library.if_(
                                        library.or_(
                                            library.not_(
                                                library.is_tag(
                                                    builder.field(builder.use("clause_type"), "type", "type"),
                                                    ["any_int", "i16", "i32", "i64", "u32"],
                                                )
                                            ),
                                            builder.field(builder.use("clause_type"), "opt"),
                                        ),
                                        context_error(
                                            library,
                                            context,
                                            builder.use("clause_path"),
                                            clause,
                                            " must be a non-optional integer, but the expression has type ",
                                            library.call("type_debug", builder.use("clause_type")),
                                        ),
                                    ),
                                ),
                            ),
                            tokens_push(builder.use("out"), builder.field(builder.use("clause_built"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            library.return_value(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    library.function(
        "select_build", ("tup", "select", "query_context", ("list", "str"), "res_count"), "built", select_build
    )

    # ---- select_body.rs

    def select_body_named_source_build():
        context, path, source = library.argument_element(0), library.argument_element(1), library.argument_element(2)
        return [
            builder.let("out", new_tokens()),
            builder.let(
                "fields",
                library.match(
                    builder.field(source, "source"),
                    "join_source",
                    [
                        (
                            "subsel",
                            library.block_value(
                                builder.let(
                                    "subselect_built",
                                    library.call(
                                        "select_body_build_internal",
                                        builder.tuple(
                                            builder.use("join_source"),
                                            context,
                                            library.call("scope_new"),
                                            path_push(path, "From subselect"),
                                            library.variant("res_count", "many"),
                                        ),
                                    ),
                                ),
                                tokens_push(builder.use("out"), "("),
                                tokens_push(builder.use("out"), builder.field(builder.use("subselect_built"), "sql")),
                                tokens_push(builder.use("out"), ")"),
                                builder.field(builder.use("subselect_built"), "type"),
                            ),
                        ),
                        (
                            "table",
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, context, builder.use("join_source"))),
                                    context_error(
                                        library,
                                        context,
                                        path_push(path, "From"),
                                        "No known table with id ",
                                        table_ref_debug(library, builder.use("join_source")),
                                    ),
                                    library.return_value(library.empty_built()),
                                ),
                                builder.let("info", lookup_table(library, context, builder.use("join_source"))),
                                builder.let("table_key", builder.use("join_source")),
                                tokens_push_identifier(
                                    builder.use("out"), library.accessor(builder.use("info"), "sql_name")
                                ),
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                tokens_push(builder.use("out"), builder.field(builder.use("join_source"), "name")),
                                tokens_push(builder.use("out"), "("),
                                function_arguments(
                                    context, path, builder.use("out"), builder.field(builder.use("join_source"), "args")
                                ),
                                tokens_push(builder.use("out"), ")"),
                                library.if_value(
                                    library.equal(
                                        builder.field(builder.use("join_source"), "name"), library.string("rarray")
                                    ),
                                    library.new_list(
                                        "binding_type",
                                        library.make_record(
                                            "binding_type",
                                            entry(
                                                "binding",
                                                library.make_record(
                                                    "binding",
                                                    entry("id", library.string("value")),
                                                    entry("table_id", library.string("")),
                                                ),
                                            ),
                                            entry("type", library.simple("i32")),
                                        ),
                                    ),
                                    library.new_list("binding_type"),
                                ),
                            ),
                        ),
                    ],
                ),
            ),
            alias_fields(builder.field(source, "alias"), builder.use("fields"), builder.use("out"), None, None),
        ]

    library.function(
        "select_body_named_source_build",
        ("tup", "query_context", ("list", "str"), "select_body_named_source"),
        "built",
        select_body_named_source_build,
    )

    def select_body_build_internal():
        query, context, inject, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
            library.argument_element(4),
        )

        def query_get(field):
            return library.accessor(query, "get_" + field)

        return [
            builder.let(
                "from_built",
                library.call("select_body_named_source_build", builder.tuple(context, path, query_get("table"))),
            ),
            builder.let("scope", library.call("scope_clone", inject)),
            library.each(
                builder.field(builder.use("from_built"), "type"),
                "from_field",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("from_field"), "binding"),
                        builder.field(builder.use("from_field"), "type"),
                    ),
                ),
            ),
            builder.let("join_sqls", library.new_list("str")),
            library.cell("join_index", library.int_(0)),
            library.each(
                query_get("join"),
                "join",
                builder.let("join_path", path_push(path, "Join ", library.to_string(library.cell_value("join_index")))),
                library.cell_set("join_index", library.add(library.cell_value("join_index"), library.int_(1))),
                builder.let("join_tokens", new_tokens()),
                tokens_push(
                    builder.use("join_tokens"),
                    library.match(
                        builder.field(builder.use("join"), "type"),
                        "_",
                        [(join_type, library.string(sql)) for join_type, sql in SELECT_BODY_JOIN_SQL.items()],
                    ),
                ),
                tokens_push(builder.use("join_tokens"), "join"),
                builder.let(
                    "join_built",
                    library.call(
                        "select_body_named_source_build",
                        builder.tuple(context, builder.use("join_path"), builder.field(builder.use("join"), "source")),
                    ),
                ),
                tokens_push(builder.use("join_tokens"), builder.field(builder.use("join_built"), "sql")),
                library.call(
                    "join_scope_add",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("join"), "type"),
                        builder.field(builder.use("join_built"), "type"),
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("join"), "on"),
                    "on",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("join_tokens"), "on"),
                            builder.let(
                                "on_built",
                                library.build(
                                    context, builder.use("join_path"), builder.use("scope"), builder.use("on")
                                ),
                            ),
                            tokens_push(builder.use("join_tokens"), builder.field(builder.use("on_built"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("join_tokens"))),
            ),
            builder.let("out", new_tokens()),
            tokens_push(builder.use("out"), "select"),
            library.if_(query_get("distinct"), tokens_push(builder.use("out"), "distinct")),
            library.if_(
                library.equal(library.length(query_get("returning")), library.int_(0)),
                context_error(library, context, path, "Select must have at least one output, but outputs are empty"),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_values_build",
                    builder.tuple(
                        context, path, builder.use("scope"), builder.use("out"), query_get("returning"), result_count
                    ),
                ),
            ),
            tokens_push(builder.use("out"), "from"),
            tokens_push(builder.use("out"), builder.field(builder.use("from_built"), "sql")),
            library.each(
                builder.use("join_sqls"), "join_sql", tokens_push(builder.use("out"), builder.use("join_sql"))
            ),
            where_clause(library, builder.use("out"), context, path, query_get("where_"), builder.use("scope")),
            library.if_(
                library.less(library.int_(0), library.length(query_get("group"))),
                tokens_push(builder.use("out"), "group by"),
                library.cell("group_index", library.int_(0)),
                library.each(
                    query_get("group"),
                    "group_expression",
                    builder.let(
                        "group_path",
                        path_push(path, "Group by clause ", library.to_string(library.cell_value("group_index"))),
                    ),
                    library.if_(
                        library.less(library.int_(0), library.cell_value("group_index")),
                        tokens_push(builder.use("out"), ","),
                    ),
                    library.cell_set("group_index", library.add(library.cell_value("group_index"), library.int_(1))),
                    builder.let(
                        "group_built",
                        library.build(
                            context, builder.use("group_path"), builder.use("scope"), builder.use("group_expression")
                        ),
                    ),
                    tokens_push(builder.use("out"), builder.field(builder.use("group_built"), "sql")),
                ),
            ),
            order_clause(
                library, builder.use("out"), context, path, query_get("order"), builder.use("scope"), "Order by clause "
            ),
            *[
                builder.match_of(
                    query_get(clause),
                    "clause_value",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("out"), clause),
                            builder.let("clause_path", path_push(path, label)),
                            builder.let(
                                "clause_built",
                                library.build(
                                    context,
                                    builder.use("clause_path"),
                                    builder.use("scope"),
                                    builder.use("clause_value"),
                                ),
                            ),
                            library.drop(
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        context,
                                        builder.use("clause_path"),
                                        builder.field(builder.use("clause_built"), "type"),
                                        library.one_binding_type(library.make_type("i64")),
                                    ),
                                )
                            ),
                            tokens_push(builder.use("out"), builder.field(builder.use("clause_built"), "sql")),
                        ),
                    ),
                )
                for clause, label in [("limit", "Limit"), ("offset", "Offset")]
            ],
            library.if_(
                library.less(library.int_(0), library.length(query_get("junctions"))),
                tokens_push(
                    builder.use("out"),
                    library.call(
                        "junction_build", builder.tuple(context, path, builder.use("out_type"), query_get("junctions"))
                    ),
                ),
            ),
            library.return_value(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    library.function(
        "select_body_build_internal",
        ("tup", "select_body", "query_context", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )

    # ---- insert.rs

    def table_scope(info, table_key, alias):
        """A scope of the table's fields (bound under `alias` when given)."""
        return builder.sequence(
            builder.let("scope", library.call("scope_new")),
            library.each(
                library.accessor(info, "fields"),
                "table_field",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        library.make_record(
                            "binding",
                            entry("id", builder.field(builder.use("table_field"), "field_id")),
                            entry("table_id", alias if alias is not None else table_key),
                        ),
                        builder.field(builder.use("table_field"), "type"),
                    ),
                ),
            ),
        )

    def insert_intro(query_get):
        return [
            tokens_push(builder.use("out"), "insert"),
            builder.match_of(
                query_get("on_conflict"),
                "on_conflict",
                builder.sequence(),
                (
                    "some",
                    builder.match_of(
                        builder.use("on_conflict"),
                        "_",
                        builder.sequence(),
                        *[(conflict, tokens_push(builder.use("out"), sql)) for conflict, sql in CONFLICT_SQL.items()],
                    ),
                ),
            ),
            tokens_push(builder.use("out"), "into"),
        ]

    def insert_conflict(context, path, query_get, info, table_field):
        """The crate's conflict clause: a target-less `do_nothing` is the `or ignore` above."""
        return [
            builder.let(
                "conflict",
                library.match(
                    builder.use("on_conflict"),
                    "conflict_payload",
                    [
                        ("do_nothing", library.some(("list", "field_ref"), library.new_list("field_ref"))),
                        ("do_nothing_on", library.some(("list", "field_ref"), builder.use("conflict_payload"))),
                        (
                            "do_update",
                            library.some(
                                ("list", "field_ref"), builder.field(builder.use("conflict_payload"), "conflict")
                            ),
                        ),
                    ],
                    library.none(("list", "field_ref")),
                ),
            ),
            builder.let(
                "set",
                library.match(
                    builder.use("on_conflict"),
                    "conflict_payload",
                    [
                        (
                            "do_update",
                            library.some(("list", "set_pair"), builder.field(builder.use("conflict_payload"), "set")),
                        )
                    ],
                    library.none(("list", "set_pair")),
                ),
            ),
            builder.match_of(
                builder.use("conflict"),
                "conflict_fields",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        *conflict_target(library, context, path, query_get, table_field),
                        builder.match_of(
                            builder.use("set"),
                            "set_pairs",
                            None,
                            ("some", builder.sequence(*conflict_update(library, context, path, query_get, info))),
                            ("none", tokens_push(builder.use("out"), "do nothing")),
                        ),
                    ),
                ),
            ),
        ]

    library.function(
        "insert_build",
        ("tup", "insert", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(library, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    def index_hint(query, out):
        return builder.match_of(
            library.accessor(query, "get_index_hint"),
            "index_hint",
            builder.sequence(),
            (
                "some",
                builder.match_of(
                    builder.use("index_hint"),
                    "index_name",
                    None,
                    (
                        "indexed_by",
                        builder.sequence(
                            tokens_push(out, "indexed by"), tokens_push_identifier(out, builder.use("index_name"))
                        ),
                    ),
                    ("not_indexed", tokens_push(out, "not indexed")),
                ),
            ),
        )

    library.function(
        "update_build",
        ("tup", "update", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(
            library, lambda query: [index_hint(query, builder.use("out"))], partial(where_clause, library)
        ),
    )

    library.function(
        "delete_build",
        ("tup", "delete", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            library,
            lambda query: [index_hint(query, builder.use("out"))],
            lambda context, path: [
                context_error(
                    library, context, path, "SQLite doesn't support `delete ... using`, use a subquery in the `where`"
                )
            ],
            partial(where_clause, library),
        ),
    )

    library.function(
        "query_body_build",
        ("tup", "query_body", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "body",
                    [
                        (
                            "select",
                            library.call(
                                "select_build",
                                builder.tuple(
                                    builder.use("body"),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    library.argument_element(3),
                                ),
                            ),
                        ),
                        (
                            "select_body",
                            library.call(
                                "select_body_build_internal",
                                builder.tuple(
                                    builder.use("body"),
                                    library.argument_element(1),
                                    library.call("scope_new"),
                                    library.argument_element(2),
                                    library.argument_element(3),
                                ),
                            ),
                        ),
                        (
                            "insert",
                            library.call(
                                "insert_build",
                                builder.tuple(
                                    builder.use("body"),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    library.argument_element(3),
                                ),
                            ),
                        ),
                        (
                            "update",
                            library.call(
                                "update_build",
                                builder.tuple(
                                    builder.use("body"),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    library.argument_element(3),
                                ),
                            ),
                        ),
                        (
                            "delete",
                            library.call(
                                "delete_build",
                                builder.tuple(
                                    builder.use("body"),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    library.argument_element(3),
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    # ---- builders (mod.rs)

    for object_name in ["select", "select_body"]:
        add_returns(library, object_name)
        setter(library, object_name, "where_", "where_", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "group", "group", ("list", "expr"))
        setter(library, object_name, "limit", "limit", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "offset", "offset", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "distinct", "distinct", "bool")
        library.method(
            object_name,
            "order",
            ("tup", "expr", "order"),
            None,
            lambda: [
                library.push(
                    library.inner("order"),
                    library.make_record(
                        "order_by",
                        entry("expr", library.argument_element(0)),
                        entry("order", library.argument_element(1)),
                    ),
                )
            ],
        )
        library.method(
            object_name,
            "orders",
            ("list", ("tup", "expr", "order")),
            None,
            lambda: [
                library.each(
                    library.call("order_bys", builder.use("arg")),
                    "order_by",
                    library.push(library.inner("order"), builder.use("order_by")),
                )
            ],
        )
    pusher(library, "select", "join", "join", "join")
    pusher(library, "select", "junction", "junction", "junction")
    setter(library, "select", "having", "having", "expr", lambda value: library.some("expr", value))
    setter(library, "select", "with", "with", "with", lambda value: library.some("with", value))
    pusher(library, "select_body", "join", "join", "select_body_join")
    pusher(library, "select_body", "junction", "junctions", "junction")
    for object_name in ["insert", "update", "delete"]:
        add_returns(library, object_name)
    setter(
        library,
        "insert",
        "on_conflict",
        "on_conflict",
        "insert_conflict",
        lambda value: library.some("insert_conflict", value),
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
                        library.make_record(
                            "do_update",
                            entry("conflict", field_references(library, library.argument_element(0))),
                            entry("set", set_pairs(library, library.argument_element(1))),
                        ),
                    ),
                ),
            )
        ],
    )
    setter(library, "insert", "source", "source", "insert_source")
    for object_name in ["update", "delete"]:
        setter(library, object_name, "where_", "where_", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "alias", "alias", "str", lambda value: library.some("str", value))
        setter(
            library,
            object_name,
            "index_hint",
            "index_hint",
            "index_hint",
            lambda value: library.some("index_hint", value),
        )
    pusher(library, "update", "from", "from", "named_source")
    pusher(library, "delete", "using", "using", "named_source")
    setter(library, "delete", "with", "with", "with", lambda value: library.some("with", value))

    def table_source(table):
        return library.make_record(
            "named_source",
            entry("alias", library.none("str")),
            entry("index_hint", library.none("index_hint")),
            entry("source", library.variant("join_source", "table", library.accessor(table, "id"))),
        )

    def new_select(source):
        return new_defaulted(library, "select", source, SELECT_FIELDS)

    def new_select_body(source):
        return new_defaulted(library, "select_body", source, SELECT_BODY_FIELDS)

    library.function(
        "new_select", "table", "select", lambda: [library.return_value(new_select(table_source(builder.use("arg"))))]
    )
    library.function(
        "new_select_from", "named_source", "select", lambda: [library.return_value(new_select(builder.use("arg")))]
    )
    library.function(
        "new_select_body",
        "table",
        "select_body",
        lambda: [
            library.return_value(
                new_select_body(
                    library.make_record(
                        "select_body_named_source",
                        entry("alias", library.none("str")),
                        entry(
                            "source",
                            library.variant(
                                "select_body_join_source", "table", library.accessor(builder.use("arg"), "id")
                            ),
                        ),
                    )
                )
            )
        ],
    )
    library.function(
        "new_select_body_from",
        "select_body_named_source",
        "select_body",
        lambda: [library.return_value(new_select_body(builder.use("arg")))],
    )

    library.function(
        "new_insert",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "insert",
        lambda: [
            *duplicate_check(library, "insert", "key"),
            library.return_value(
                library.new(
                    "insert",
                    entry("on_conflict", library.none("insert_conflict")),
                    entry("returning", library.new_list("returning")),
                    entry(
                        "source",
                        library.variant("insert_source", "values", set_pairs(library, library.argument_element(1))),
                    ),
                    entry("table", library.accessor(library.argument_element(0), "id")),
                )
            ),
        ],
    )
    library.function(
        "new_update",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "update",
        lambda: [
            *duplicate_check(library, "update", "key"),
            library.return_value(
                library.new(
                    "update",
                    entry("alias", library.none("str")),
                    entry("from", library.new_list("named_source")),
                    entry("index_hint", library.none("index_hint")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.accessor(library.argument_element(0), "id")),
                    entry("values", set_pairs(library, library.argument_element(1))),
                    entry("where_", library.none("expr")),
                )
            ),
        ],
    )
    library.function(
        "new_delete",
        "table",
        "delete",
        lambda: [
            library.return_value(
                library.new(
                    "delete",
                    entry("alias", library.none("str")),
                    entry("using", library.new_list("named_source")),
                    entry("index_hint", library.none("index_hint")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.accessor(builder.use("arg"), "id")),
                    entry("where_", library.none("expr")),
                    entry("with", library.none("with")),
                )
            )
        ],
    )
    for kind in ["delete", "insert", "select", "select_body", "update"]:
        library.function(
            "body_" + kind,
            kind,
            "query_body",
            lambda kind=kind: [library.return_value(library.variant("query_body", kind, builder.use("arg")))],
        )
        if kind == "select_body":
            continue
        library.function(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [
                library.return_value(
                    library.make_record(
                        "query",
                        entry("name", library.argument_element(1)),
                        entry("body", library.variant("query_body", kind, library.argument_element(0))),
                        entry("res_count", library.argument_element(2)),
                        entry("res_name", library.none("str")),
                    )
                )
            ],
        )
        library.function(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [
                library.return_value(
                    library.make_record(
                        "query",
                        entry("name", library.argument_element(1)),
                        entry("body", library.variant("query_body", kind, library.argument_element(0))),
                        entry("res_count", library.argument_element(2)),
                        entry("res_name", library.some("str", library.argument_element(3))),
                    )
                )
            ],
        )

    # named sources, joins, junctions, ctes
    library.function(
        "named_source",
        ("tup", "join_source", ("opt", "str"), ("opt", "index_hint")),
        "named_source",
        lambda: [
            library.return_value(
                library.make_record(
                    "named_source",
                    entry("alias", library.argument_element(1)),
                    entry("index_hint", library.argument_element(2)),
                    entry("source", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "join_source_empty",
        "()",
        "join_source",
        lambda: [library.return_value(library.variant("join_source", "empty"))],
    )
    library.function(
        "join_source_table",
        "table",
        "join_source",
        lambda: [
            library.return_value(library.variant("join_source", "table", library.accessor(builder.use("arg"), "id")))
        ],
    )
    library.function(
        "join_source_table_id",
        "str",
        "join_source",
        lambda: [library.return_value(library.variant("join_source", "table", builder.use("arg")))],
    )
    library.function(
        "join_source_subsel",
        "select",
        "join_source",
        lambda: [library.return_value(library.variant("join_source", "subsel", builder.use("arg")))],
    )
    library.function(
        "join_source_func",
        ("tup", "str", ("list", "expr")),
        "join_source",
        lambda: [
            library.return_value(
                library.variant(
                    "join_source",
                    "func",
                    library.make_record(
                        "function_source",
                        entry("name", library.argument_element(0)),
                        entry("args", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "join_source_nested",
        ("tup", "named_source", ("list", "join")),
        "join_source",
        lambda: [
            library.return_value(
                library.variant(
                    "join_source",
                    "nested_join",
                    library.make_record(
                        "nested_join",
                        entry("base", library.argument_element(0)),
                        entry("joins", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "join",
        ("tup", "join_type", "named_source", ("opt", "expr")),
        "join",
        lambda: [
            library.return_value(
                library.make_record(
                    "join",
                    entry("on", library.argument_element(2)),
                    entry("source", library.argument_element(1)),
                    entry("type", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "select_body_named_source",
        ("tup", "select_body_join_source", ("opt", "str")),
        "select_body_named_source",
        lambda: [
            library.return_value(
                library.make_record(
                    "select_body_named_source",
                    entry("alias", library.argument_element(1)),
                    entry("source", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "select_body_join_source_table",
        "table",
        "select_body_join_source",
        lambda: [
            library.return_value(
                library.variant("select_body_join_source", "table", library.accessor(builder.use("arg"), "id"))
            )
        ],
    )
    library.function(
        "select_body_join_source_table_id",
        "str",
        "select_body_join_source",
        lambda: [library.return_value(library.variant("select_body_join_source", "table", builder.use("arg")))],
    )
    library.function(
        "select_body_join_source_subsel",
        "select_body",
        "select_body_join_source",
        lambda: [library.return_value(library.variant("select_body_join_source", "subsel", builder.use("arg")))],
    )
    library.function(
        "select_body_join_source_func",
        ("tup", "str", ("list", "expr")),
        "select_body_join_source",
        lambda: [
            library.return_value(
                library.variant(
                    "select_body_join_source",
                    "func",
                    library.make_record(
                        "function_source",
                        entry("name", library.argument_element(0)),
                        entry("args", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "select_body_join",
        ("tup", "join_type", "select_body_named_source", ("opt", "expr")),
        "select_body_join",
        lambda: [
            library.return_value(
                library.make_record(
                    "select_body_join",
                    entry("on", library.argument_element(2)),
                    entry("source", library.argument_element(1)),
                    entry("type", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "junction",
        ("tup", "junction_op", "query_body"),
        "junction",
        lambda: [
            library.return_value(
                library.make_record(
                    "junction", entry("body", library.argument_element(1)), entry("op", library.argument_element(0))
                )
            )
        ],
    )
    library.function(
        "cte_new",
        ("tup", "str", "query_body"),
        "cte",
        lambda: [
            library.return_value(
                library.new(
                    "cte",
                    entry("body", library.argument_element(1)),
                    entry("body_junctions", library.new_list("junction")),
                    entry("columns", library.new_list("cte_column")),
                    entry("table_id", library.argument_element(0)),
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
                library.make_record(
                    "cte_column",
                    entry("field_id", library.argument_element(0)),
                    entry("sql_name", library.argument_element(0)),
                    entry("type", library.some("type", library.argument_element(1))),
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
                library.make_record(
                    "cte_column",
                    entry("field_id", builder.use("arg")),
                    entry("sql_name", builder.use("arg")),
                    entry("type", library.none("type")),
                ),
            )
        ],
    )
    pusher(library, "cte", "body_junction", "body_junctions", "junction")
    library.function(
        "with_new",
        ("tup", ("list", "cte"), "bool"),
        "with",
        lambda: [
            library.return_value(
                library.make_record(
                    "with", entry("ctes", library.argument_element(0)), entry("recursive", library.argument_element(1))
                )
            )
        ],
    )
    library.function(
        "insert_source_rows",
        ("tup", ("list", "field"), ("list", ("list", "expr"))),
        "insert_source",
        lambda: [
            library.return_value(
                library.variant(
                    "insert_source",
                    "rows",
                    library.make_record(
                        "insert_rows",
                        entry("columns", field_references(library, library.argument_element(0))),
                        entry("rows", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "insert_source_select",
        ("tup", ("list", "field"), "select"),
        "insert_source",
        lambda: [
            library.return_value(
                library.variant(
                    "insert_source",
                    "select",
                    library.make_record(
                        "insert_select",
                        entry("columns", field_references(library, library.argument_element(0))),
                        entry("select", library.argument_element(1)),
                    ),
                )
            )
        ],
    )
    library.function(
        "insert_conflict_do_nothing_on",
        ("list", "field"),
        "insert_conflict",
        lambda: [
            library.return_value(
                library.variant("insert_conflict", "do_nothing_on", field_references(library, builder.use("arg")))
            )
        ],
    )
    library.function(
        "returning",
        ("tup", "expr", ("opt", "str")),
        "returning",
        lambda: [library.return_value(returning(library, library.argument_element(0), library.argument_element(1)))],
    )

    # ---- generate: queries against a version

    library.function(
        "version_tables_info",
        "version",
        ("map", "str", "table_info"),
        lambda: [
            builder.let("out", library.new_map("str", "table_info")),
            library.each(
                library.accessor(builder.use("arg"), "tables"),
                "table",
                builder.let("fields", library.new_list("field_info")),
                library.each(
                    library.accessor(builder.use("table"), "fields"),
                    "field",
                    library.push(
                        builder.use("fields"),
                        library.make_record(
                            "field_info",
                            entry("field_id", library.accessor(builder.use("field"), "key")),
                            entry("sql_name", library.accessor(builder.use("field"), "id")),
                            entry("type", builder.field(library.accessor(builder.use("field"), "type"), "type")),
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("out"),
                    "put",
                    builder.tuple(
                        library.accessor(builder.use("table"), "id"),
                        library.new(
                            "table_info",
                            entry("sql_name", library.accessor(builder.use("table"), "id")),
                            entry("fields", builder.use("fields")),
                        ),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    library.function("build_query", ("tup", "version", "query"), "query_res", lambda: build_query(library))
    for kind in ["insert", "update", "delete"]:
        library.function(
            kind + "_build_migration",
            ("tup", kind, "version"),
            "str",
            lambda kind=kind: [
                builder.let(
                    "query_context",
                    library.call(
                        "query_context_new",
                        builder.tuple(
                            library.call("errs_new"), library.call("version_tables_info", library.argument_element(1))
                        ),
                    ),
                ),
                library.return_value(
                    builder.field(
                        library.call(
                            kind + "_build",
                            builder.tuple(
                                library.argument_element(0),
                                builder.use("query_context"),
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

    library.function(
        "migration_default_sql",
        ("tup", "migrate_context", ("list", "str"), "str", "field", "expr"),
        "str",
        lambda: [
            builder.let("field", library.argument_element(3)),
            builder.let("field_type", builder.field(library.accessor(builder.use("field"), "type"), "type")),
            builder.let("tables", library.new_map("str", "table_info")),
            builder.call_method(
                builder.use("tables"),
                "put",
                builder.tuple(
                    library.argument_element(2),
                    library.new(
                        "table_info",
                        entry("sql_name", library.argument_element(2)),
                        entry(
                            "fields",
                            library.new_list(
                                "field_info",
                                library.make_record(
                                    "field_info",
                                    entry("field_id", library.accessor(builder.use("field"), "id")),
                                    entry("sql_name", library.accessor(builder.use("field"), "id")),
                                    entry("type", builder.use("field_type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "query_context",
                library.call(
                    "query_context_new",
                    builder.tuple(library.accessor(library.argument_element(0), "errs"), builder.use("tables")),
                ),
            ),
            builder.let(
                "default_built",
                library.build(
                    builder.use("query_context"),
                    library.argument_element(1),
                    library.call("scope_new"),
                    library.argument_element(4),
                ),
            ),
            library.call(
                "check_assignable",
                builder.tuple(
                    library.accessor(builder.use("query_context"), "errs"),
                    library.argument_element(1),
                    library.make_record(
                        "type",
                        entry("arr", library.false()),
                        entry("opt", library.false()),
                        entry("type", builder.field(builder.use("field_type"), "type")),
                    ),
                    builder.field(builder.use("default_built"), "type"),
                    library.some("expr", library.argument_element(4)),
                ),
            ),
            library.if_(
                library.less(library.int_(0), library.length(library.accessor(builder.use("query_context"), "args"))),
                library.call_method(
                    library.accessor(builder.use("query_context"), "errs"),
                    "err",
                    builder.tuple(
                        library.argument_element(1),
                        library.concatenate(
                            "Default expressions must not have any parameters, but this has ",
                            library.to_string(library.length(library.accessor(builder.use("query_context"), "args"))),
                            " parameters",
                        ),
                    ),
                ),
            ),
            library.return_value(builder.field(builder.use("default_built"), "sql")),
        ],
    )


def exports(library):
    from .sqlite_expr import BINARY_OPERATORS, LITERALS, ORDERS, PREFIX_OPERATORS
    from .sqlite_schema import USER_PRIMITIVES

    builder = library.builder

    def function_of(name):
        return builder.field(builder.use("function_" + name), "func")

    def type_of(name):
        return library.type_(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, function_of(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(library, function_of, type_of, group),
        *exports_schema(
            library,
            function_of,
            type_of,
            group,
            USER_PRIMITIVES,
            lambda: [entry("rowid_field", function_of("table_rowid_field"))],
        ),
        entry(
            "primitives",
            group(
                "primitive",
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
        *exports_fields(library, function_of, type_of, group, USER_PRIMITIVES),
        entry(
            "expr",
            builder.record(
                entry("type", type_of("expr")),
                entry("view_type", type_of("expr_view")),
                *[entry(tag, function_of(tag)) for tag, _, _ in LITERALS],
                entry("lit_null", function_of("lit_null")),
                entry("lit_array", function_of("lit_array")),
                entry("paren", function_of("expr_paren")),
                entry("param", function_of("expr_param")),
                entry("field", function_of("expr_field")),
                entry("field_ref", function_of("expr_field_ref")),
                entry("bin_op", function_of("expr_bin_op")),
                entry("bin_op_chain", function_of("expr_bin_op_chain")),
                entry("prefix_op", function_of("expr_prefix_op")),
                entry("between", function_of("expr_between")),
                entry("call", function_of("expr_call")),
                entry("call_type", type_of("expr_call")),
                entry("case", function_of("expr_case")),
                entry("cast", function_of("expr_cast")),
                entry("collate", function_of("expr_collate")),
                entry("exists", function_of("expr_exists")),
                entry("select", function_of("expr_select")),
                entry("like", function_of("expr_like")),
                entry("window", function_of("expr_window")),
                entry("window_frame", function_of("window_frame")),
                entry("fixed_offset", function_of("fixed_offset")),
                entry("order_by_type", type_of("order_by")),
                entry("and", function_of("expr_and")),
                entry("or", function_of("expr_or")),
                entry("field_param", function_of("field_param")),
                entry("field_eq", function_of("expr_field_eq")),
                entry("field_gt", function_of("expr_field_gt")),
                entry("field_gte", function_of("expr_field_gte")),
                entry("field_lt", function_of("expr_field_lt")),
                entry("field_lte", function_of("expr_field_lte")),
                entry("set_field", function_of("set_field")),
            ),
        ),
        *exports_operators(library, function_of, type_of, group, BINARY_OPERATORS, ORDERS, PREFIX_OPERATORS),
        *exports_frames(library, function_of, type_of, group),
        entry(
            "fns",
            builder.record(
                *[
                    entry(function_name, function_of("fn_" + function_name))
                    for function_name in [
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
                entry("as_utc", function_of("as_utc")),
                entry("opt", group("fn_opt", ["never", "any_arg", "always"])),
                entry("compute_type", type_of("compute_type")),
                entry("compute_type_const", function_of("compute_type_const")),
                entry("ctx_type", type_of("query_context")),
                entry("binding_type_type", type_of("binding_type")),
                entry("binding_type", type_of("binding")),
                entry("assert_scalar", function_of("assert_scalar")),
                entry("check_general_same_type", function_of("check_general_same_type")),
            ),
        ),
        entry(
            "res_count",
            builder.record(
                entry("type", type_of("res_count")),
                *[entry(tag, function_of("res_count_" + tag)) for tag in ["many", "maybe_one", "none", "one"]],
            ),
        ),
        entry(
            "select",
            builder.record(
                entry("type", type_of("select")),
                entry("new", function_of("new_select")),
                entry("new_from", function_of("new_select_from")),
                entry("build_query", function_of("select_build_query")),
                entry("build_query_named_res", function_of("select_build_query_named_res")),
                entry("body", function_of("body_select")),
            ),
        ),
        *exports_select_body(library, function_of, type_of, group),
        entry(
            "insert_conflict",
            builder.record(
                *[
                    entry(tag, function_of("insert_conflict_" + tag))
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
            builder.record(
                entry("rows", function_of("insert_source_rows")), entry("select", function_of("insert_source_select"))
            ),
        ),
        entry(
            "index_hint",
            builder.record(
                entry("indexed_by", function_of("index_hint_indexed_by")),
                entry("not_indexed", function_of("index_hint_not_indexed")),
            ),
        ),
        entry("join_type", group("join_type", ["cross", "full", "inner", "left", "right"])),
        entry(
            "source",
            builder.record(
                entry("named", function_of("named_source")),
                entry("empty", function_of("join_source_empty")),
                entry("table", function_of("join_source_table")),
                entry("table_id", function_of("join_source_table_id")),
                entry("subsel", function_of("join_source_subsel")),
                entry("func", function_of("join_source_func")),
                entry("nested", function_of("join_source_nested")),
                entry("join", function_of("join")),
                entry("select_body_named", function_of("select_body_named_source")),
                entry("select_body_table", function_of("select_body_join_source_table")),
                entry("select_body_table_id", function_of("select_body_join_source_table_id")),
                entry("select_body_subsel", function_of("select_body_join_source_subsel")),
                entry("select_body_func", function_of("select_body_join_source_func")),
                entry("select_body_join", function_of("select_body_join")),
                entry("join_type", type_of("join")),
                entry("select_body_join_type", type_of("select_body_join")),
                entry("named_type", type_of("named_source")),
                entry("select_body_named_type", type_of("select_body_named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(
                entry("new", function_of("junction")),
                *[
                    entry(tag, function_of("junction_op_" + tag))
                    for tag, _, _ in [("except", 0, 0), ("intersect", 0, 0), ("union", 0, 0), ("union_all", 0, 0)]
                ],
            ),
        ),
        *exports_tail(library, function_of, type_of, group),
        entry("index_hint_type", type_of("index_hint")),
        *exports_results(library, function_of, type_of, group),
    )
