"""good_ormning_mariadb.atz, query part: the statements of `mariadb/query/{select,select_body,insert,update,delete,
utils}.rs`, their builders (`mariadb/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query
built against a version yields its SQL (text pieces between the parameter markers' arguments), the parameters (the
crate's `rust_args`) and the result columns."""

from functools import partial

from ..source_builder import entry
from .query_common import (
    table_ref_debug,
    unknown_table,
    add_returns,
    column_checks,
    duplicate_check,
    field_references,
    new_defaulted,
    pusher,
    query_errors,
    query_head,
    returning,
    returning_count_check,
    returning_one,
    set_pairs,
    setter,
    where_clause,
)
from . import mariadb_expr
from .common import contains, text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import built, empty_built, one_binding_type, path_push
from .mariadb_expr import MARKER, context_error, simple
from .mariadb_schema import FIELD_FUNCTIONS, FOREIGN_KEY_ACTIONS, PRIMITIVES, TYPE_FUNCTIONS
from .schema_common import SEPARATOR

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


def declare(library):
    builder = library.builder
    declare_constructors(library)
    library.enum("res_count", [tag for tag, _ in RES_COUNTS])
    library.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    library.enum("join_type", JOIN_TYPES)
    library.union("join_condition", [("natural", None), ("on", "expr"), ("using", ("list", "str"))])
    library.record(
        "unnest_source",
        [("param", "str"), ("types", ("list", "type")), ("with_ordinality", "bool"), ("columns", ("list", "str"))],
    )
    library.union("join_source", [("empty", None), ("subsel", "select"), ("table", "str"), ("unnest", "unnest_source")])
    library.record("named_source", [("alias", ("opt", "str")), ("source", "join_source")])
    library.record(
        "join", [("condition", ("opt", "join_condition")), ("source", "named_source"), ("type", "join_type")]
    )
    # a `using`/natural join's merged column: its name and the left and right bindings
    library.record("merged_col", [("col", "str"), ("left", "binding"), ("right", "binding")])
    library.enum("junction_op", [tag for tag, _ in JUNCTIONS])
    library.record("junction", [("body", "query_body"), ("op", "junction_op")])
    library.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    library.object("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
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
    library.union("insert_conflict", [("duplicate_key_update", ("list", "set_pair")), ("replace", None)])
    library.record("insert_rows", [("columns", ("list", "field_ref")), ("rows", ("list", ("list", "expr")))])
    library.record("insert_select", [("columns", ("list", "field_ref")), ("select", "select")])
    library.union(
        "insert_source", [("rows", "insert_rows"), ("select", "insert_select"), ("values", ("list", "set_pair"))]
    )
    library.record("select_fetch", [("quantity", ("opt", "expr")), ("with_ties", "bool")])
    library.enum("select_lock", [tag for tag, _ in LOCKS])
    library.record("named_window", [("name", "str"), ("spec", "window_spec")])
    library.object(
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
    library.object(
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
    library.object(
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
    library.object(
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
    library.object(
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
    library.record(
        "query", [("name", "str"), ("body", "query_body"), ("res_count", "res_count"), ("res_name", ("opt", "str"))]
    )
    library.record("column", [("name", "str"), ("type", "type")])
    # the SQL split at the parameter markers: text pieces alternating with the markers' arguments (a single
    # parameter's `?`, a list parameter's `in` list, an unnest's table), starting and ending with text
    library.union("query_part", [("text", "str"), ("arg", "query_arg")])
    library.record(
        "query_out",
        [
            ("name", "str"),
            ("parts", ("list", "query_part")),
            ("args", ("list", "argument_declaration")),
            ("returns", ("list", "column")),
            ("res_count", "res_count"),
            ("res_name", ("opt", "str")),
        ],
    )
    library.union("query_res", [("ok", "query_out"), ("err", ("list", "str"))])

    for tag, _ in RES_COUNTS:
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
                library.match(builder.use("arg"), "_", [(tag, library.string(debug)) for tag, debug in RES_COUNTS])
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
    for tag, _ in JUNCTIONS:
        library.function(
            "junction_op_" + tag,
            "()",
            "junction_op",
            lambda tag=tag: [library.return_value(library.variant("junction_op", tag))],
        )
    for tag, _ in LOCKS:
        library.function(
            "select_lock_" + tag,
            "()",
            "select_lock",
            lambda tag=tag: [library.return_value(library.variant("select_lock", tag))],
        )
    library.function(
        "insert_conflict_replace",
        "()",
        "insert_conflict",
        lambda: [library.return_value(library.variant("insert_conflict", "replace"))],
    )

    declare_clauses(library)
    declare_select(library)
    declare_statements(library)
    declare_builders(library)
    declare_generate(library)


# ---- shorthands


def field_ref_debug(library, field_reference):
    return library.concatenate(
        "FieldRef { field_id: ",
        mariadb_expr.quoted(library, library.builder.field(field_reference, "field_id")),
        ", table_id: ",
        mariadb_expr.quoted(library, library.builder.field(field_reference, "table_id")),
        " }",
    )


def make_binding(library, id_, table_id):
    return library.make_record("binding", entry("id", id_), entry("table_id", table_id))


def binding_key(library, binding):
    return library.concatenate(
        library.builder.field(binding, "table_id"), SEPARATOR, library.builder.field(binding, "id")
    )


def build(library, context, path, scope, expr):
    return library.call("expr_build", library.builder.tuple(context, path, scope, expr))


def has_table(library, context, table_id):
    return library.builder.call_method(library.accessor(context, "tables"), "has", table_id)


def lookup_table(library, context, table_id):
    return library.builder.call_method(library.accessor(context, "tables"), "get", table_id)


def put(library, scope, binding, type_):
    return library.call("scope_put", library.builder.tuple(scope, binding, type_))


def first_where(library, list_, name, condition, value, spec):
    """The option of `value` for the first element `name` of `list_` where `condition` holds."""
    builder = library.builder
    label = library.label("first_where")
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            library.each(
                list_, name, library.if_(condition, builder.module_builder.return_to(label, library.some(spec, value)))
            ),
            builder.module_builder.return_to(label, library.none(spec)),
        ),
    )


def counted(library, name, list_, element_name, *statements):
    """`for (name, element_name) in list_.enumerate()`: `name` is the index."""
    builder = library.builder
    return builder.sequence(
        library.cell(name + "_count", library.int_(0)),
        library.each(
            list_,
            element_name,
            builder.let(name, library.cell_value(name + "_count")),
            library.cell_set(name + "_count", library.add(library.cell_value(name + "_count"), library.int_(1))),
            *statements,
        ),
    )


def comma(library, out, i):
    return library.if_(library.less(library.int_(0), i), tokens_push(library, out, ","))


def order_clause(library, out, context, path, orders, scope):
    builder = library.builder
    return library.if_(
        library.less(library.int_(0), library.length(orders)),
        tokens_push(library, out, "order by"),
        counted(
            library,
            "order_index",
            orders,
            "order_by",
            builder.let(
                "order_path",
                path_push(library, path, "Order by clause ", library.to_string(builder.use("order_index"))),
            ),
            comma(library, out, builder.use("order_index")),
            builder.let(
                "order_built",
                build(
                    library, context, builder.use("order_path"), scope, builder.field(builder.use("order_by"), "expr")
                ),
            ),
            tokens_push(library, out, builder.field(builder.use("order_built"), "sql")),
            tokens_push(library, out, library.call("order_sql", builder.field(builder.use("order_by"), "order"))),
        ),
    )


def group_scope(library, scope, out_type):
    """`scope` plus the outputs (by their local name) whose name no scope key has."""
    builder = library.builder
    return [
        builder.let("group_scope", library.call("scope_clone", scope)),
        library.each(
            out_type,
            "output_binding",
            library.if_(
                library.and_(
                    library.not_(
                        library.equal(builder.field(builder.use("output_binding"), "binding", "id"), library.string(""))
                    ),
                    library.not_(
                        contains(
                            library,
                            library.accessor(scope, "entries"),
                            lambda binding_type: builder.field(binding_type, "binding", "id"),
                            builder.field(builder.use("output_binding"), "binding", "id"),
                        )
                    ),
                ),
                put(
                    library,
                    builder.use("group_scope"),
                    make_binding(
                        library, builder.field(builder.use("output_binding"), "binding", "id"), library.string("")
                    ),
                    builder.field(builder.use("output_binding"), "type"),
                ),
            ),
        ),
    ]


def group_having(library, out, context, path, group, having):
    builder = library.builder
    return builder.sequence(
        library.if_(
            library.less(library.int_(0), library.length(group)),
            tokens_push(library, out, "group by"),
            counted(
                library,
                "group_index",
                group,
                "group_expr",
                builder.let(
                    "group_path",
                    path_push(library, path, "Group by clause ", library.to_string(builder.use("group_index"))),
                ),
                comma(library, out, builder.use("group_index")),
                builder.let(
                    "group_built",
                    build(
                        library,
                        context,
                        builder.use("group_path"),
                        builder.use("group_scope"),
                        builder.use("group_expr"),
                    ),
                ),
                tokens_push(library, out, builder.field(builder.use("group_built"), "sql")),
            ),
        ),
        builder.match_of(
            having,
            "having_expr",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, out, "having"),
                    builder.let("having_path", path_push(library, path, "Having")),
                    builder.let(
                        "having_built",
                        build(
                            library,
                            context,
                            builder.use("having_path"),
                            builder.use("group_scope"),
                            builder.use("having_expr"),
                        ),
                    ),
                    library.call(
                        "check_bool",
                        builder.tuple(
                            context, builder.use("having_path"), builder.field(builder.use("having_built"), "type")
                        ),
                    ),
                    tokens_push(library, out, builder.field(builder.use("having_built"), "sql")),
                ),
            ),
        ),
    )


def junctions_clause(library, out, context, path, junctions):
    """The junctions, each checked against (and refining) the cell `out_type`."""
    builder = library.builder
    return counted(
        library,
        "junction_index",
        junctions,
        "junction",
        builder.let(
            "junction_path", path_push(library, path, "Junction ", library.to_string(builder.use("junction_index")))
        ),
        tokens_push(
            library,
            out,
            library.match(
                builder.field(builder.use("junction"), "op"),
                "_",
                [(tag, library.string(sql)) for tag, sql in JUNCTIONS],
            ),
        ),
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
        library.cell_set(
            "out_type",
            library.call(
                "check_general_same",
                builder.tuple(
                    context,
                    builder.use("junction_path"),
                    library.cell_value("out_type"),
                    builder.field(builder.use("junction_built"), "type"),
                ),
            ),
        ),
        tokens_push(library, out, "("),
        tokens_push(library, out, builder.field(builder.use("junction_built"), "sql")),
        tokens_push(library, out, ")"),
    )


# ---- utils.rs


def declare_clauses(library):
    builder = library.builder
    context, path = library.argument_element(0), library.argument_element(1)

    def returning_values():
        context, path, scope, out, outputs, result_count = [library.argument_element(i) for i in range(6)]
        return [
            builder.let("fields", library.new_list("binding_type")),
            counted(
                library,
                "output_index",
                outputs,
                "output",
                builder.module_builder.labeled(
                    "returning_output",
                    builder.sequence(
                        comma(library, out, builder.use("output_index")),
                        builder.let(
                            "output_path",
                            path_push(library, path, "Returning ", library.to_string(builder.use("output_index"))),
                        ),
                        *returning_one(
                            library,
                            context,
                            scope,
                            out,
                            lambda: library.call_method(context, "errs"),
                            lambda: make_binding(
                                library,
                                builder.field(builder.use("field_reference"), "field_id"),
                                builder.field(builder.use("field_reference"), "table_id"),
                            ),
                        ),
                    ),
                ),
            ),
            returning_count_check(library, result_count, partial(context_error, library, context, path)),
            library.return_value(builder.use("fields")),
        ]

    returning_values_arguments = (
        "tup",
        "query_context",
        ("list", "str"),
        "scope",
        "tokens",
        ("list", "returning"),
        "res_count",
    )
    library.function("returning_values_build", returning_values_arguments, ("list", "binding_type"), returning_values)
    library.function(
        "returning_build",
        returning_values_arguments,
        ("list", "binding_type"),
        lambda: [
            library.if_(
                library.less(library.int_(0), library.length(library.argument_element(4))),
                tokens_push(library, library.argument_element(3), "returning"),
            ),
            library.return_value(
                library.call("returning_values_build", builder.tuple(*[library.argument_element(i) for i in range(6)]))
            ),
        ],
    )

    # the field of the table `key` (its info `info`) a field ref names (the crate's `fields.get(&field_ref)`)
    library.function(
        "table_field_of",
        ("tup", "str", "table_info", "field_ref"),
        ("opt", "field_info"),
        lambda: [
            library.return_value(
                library.if_value(
                    library.equal(builder.field(library.argument_element(2), "table_id"), library.argument_element(0)),
                    library.call(
                        "table_info_field",
                        builder.tuple(
                            library.argument_element(1), builder.field(library.argument_element(2), "field_id")
                        ),
                    ),
                    library.none("field_info"),
                )
            )
        ],
    )

    def set_build():
        context, path, scope, out, values, qualify = [library.argument_element(i) for i in range(6)]
        return [
            counted(
                library,
                "set_index",
                values,
                "set_pair",
                builder.module_builder.labeled(
                    "set_entry",
                    builder.sequence(
                        builder.let(
                            "set_path",
                            path_push(library, path, "Set field ", library.to_string(builder.use("set_index"))),
                        ),
                        comma(library, out, builder.use("set_index")),
                        builder.let("set_field", builder.field(builder.use("set_pair"), "field")),
                        builder.let(
                            "alias_some",
                            builder.call_method(
                                library.accessor(context, "table_aliases"),
                                "has",
                                builder.field(builder.use("set_field"), "table_id"),
                            ),
                        ),
                        builder.let(
                            "table_reference",
                            library.if_value(
                                builder.use("alias_some"),
                                builder.call_method(
                                    library.accessor(context, "table_aliases"),
                                    "get",
                                    builder.field(builder.use("set_field"), "table_id"),
                                ),
                                builder.field(builder.use("set_field"), "table_id"),
                            ),
                        ),
                        library.if_(
                            library.not_(has_table(library, context, builder.use("table_reference"))),
                            context_error(
                                library,
                                context,
                                builder.use("set_path"),
                                "Set field ",
                                field_ref_debug(library, builder.use("set_field")),
                                " is in an unknown table",
                            ),
                            builder.module_builder.return_label("set_entry"),
                        ),
                        builder.let("table_info", lookup_table(library, context, builder.use("table_reference"))),
                        builder.match_of(
                            library.call(
                                "table_info_field",
                                builder.tuple(
                                    builder.use("table_info"), builder.field(builder.use("set_field"), "field_id")
                                ),
                            ),
                            "field_info",
                            None,
                            (
                                "none",
                                context_error(
                                    library,
                                    context,
                                    builder.use("set_path"),
                                    "Set field ",
                                    field_ref_debug(library, builder.use("set_field")),
                                    " is not known",
                                ),
                            ),
                            (
                                "some",
                                builder.sequence(
                                    library.if_(
                                        qualify,
                                        library.if_else(
                                            builder.use("alias_some"),
                                            [
                                                tokens_push_identifier(
                                                    library, out, builder.field(builder.use("set_field"), "table_id")
                                                )
                                            ],
                                            [
                                                tokens_push_identifier(
                                                    library,
                                                    out,
                                                    library.accessor(builder.use("table_info"), "sql_name"),
                                                )
                                            ],
                                        ),
                                        tokens_push(library, out, "."),
                                    ),
                                    tokens_push_identifier(
                                        library, out, builder.field(builder.use("field_info"), "sql_name")
                                    ),
                                    tokens_push(library, out, "="),
                                    builder.let(
                                        "value_built",
                                        build(
                                            library,
                                            context,
                                            builder.use("set_path"),
                                            scope,
                                            builder.field(builder.use("set_pair"), "value"),
                                        ),
                                    ),
                                    library.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            library.call_method(context, "errs"),
                                            builder.use("set_path"),
                                            builder.field(builder.use("field_info"), "type"),
                                            builder.field(builder.use("value_built"), "type"),
                                            library.some("expr", builder.field(builder.use("set_pair"), "value")),
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("value_built"), "sql")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    library.function(
        "set_build",
        ("tup", "query_context", ("list", "str"), "scope", "tokens", ("list", "set_pair"), "bool"),
        None,
        set_build,
    )

    def order_limit_build():
        context, path, scope, out, orders, limit = [library.argument_element(i) for i in range(6)]
        return [
            order_clause(library, out, context, path, orders, scope),
            builder.match_of(
                limit,
                "limit_expr",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        library.call("check_limit_arg", builder.tuple(context, path, builder.use("limit_expr"))),
                        tokens_push(library, out, "limit"),
                        builder.let("limit_path", path_push(library, path, "Limit")),
                        builder.let(
                            "limit_built",
                            build(library, context, builder.use("limit_path"), scope, builder.use("limit_expr")),
                        ),
                        library.call(
                            "check_limit_type",
                            builder.tuple(
                                context, builder.use("limit_path"), builder.field(builder.use("limit_built"), "type")
                            ),
                        ),
                        tokens_push(library, out, builder.field(builder.use("limit_built"), "sql")),
                    ),
                ),
            ),
        ]

    library.function(
        "order_limit_build",
        ("tup", "query_context", ("list", "str"), "scope", "tokens", ("list", "order_by"), ("opt", "expr")),
        None,
        order_limit_build,
    )

    def cte_field(column, type_):
        return library.make_record(
            "field_info",
            entry("field_id", builder.field(column, "field_id")),
            entry("has_default", library.false()),
            entry("sql_name", builder.field(column, "sql_name")),
            entry("type", type_),
        )

    def got_type(binding_types, index):
        return builder.field(library.get(builder.field(binding_types, "type"), index), "type")

    def with_build():
        with_ = library.argument_element(2)
        return [
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "with"),
            library.if_(builder.field(with_, "recursive"), tokens_push(library, builder.use("out"), "recursive")),
            counted(
                library,
                "cte_index",
                builder.field(with_, "ctes"),
                "cte",
                comma(library, builder.use("out"), builder.use("cte_index")),
                builder.let("cte_path", path_push(library, path, "CTE ", library.to_string(builder.use("cte_index")))),
                builder.let("columns", library.accessor(builder.use("cte"), "columns")),
                builder.let("cte_table_id", library.accessor(builder.use("cte"), "table_id")),
                tokens_push_identifier(library, builder.use("out"), builder.use("cte_table_id")),
                tokens_push(library, builder.use("out"), "("),
                counted(
                    library,
                    "column_index",
                    builder.use("columns"),
                    "column",
                    comma(library, builder.use("out"), builder.use("column_index")),
                    tokens_push_identifier(
                        library, builder.use("out"), builder.field(builder.use("column"), "sql_name")
                    ),
                ),
                tokens_push(library, builder.use("out"), ")"),
                tokens_push(library, builder.use("out"), "as"),
                tokens_push(library, builder.use("out"), "("),
                library.if_(
                    builder.field(with_, "recursive"),
                    builder.let("real_errors", library.call_method(context, "errs")),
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
                    library.call_method(context, "set_errs", builder.use("real_errors")),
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
                                    cte_field(builder.use("column"), builder.use("wanted_type")),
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
                                        cte_field(
                                            builder.use("column"),
                                            got_type(builder.use("first"), builder.use("column_index")),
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
                    "cte_built",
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
                            library.length(builder.field(builder.use("cte_built"), "type")),
                            library.length(builder.use("columns")),
                        )
                    ),
                    context_error(
                        library,
                        context,
                        builder.use("cte_path"),
                        "Select returns ",
                        library.to_string(library.length(builder.field(builder.use("cte_built"), "type"))),
                        " columns but the CTE needs exactly ",
                        library.to_string(library.length(builder.use("columns"))),
                        " columns",
                    ),
                ),
                builder.let("fields", library.new_list("field_info")),
                library.range_(
                    library.length(builder.use("columns")),
                    "column_index",
                    builder.let("column", library.get(builder.use("columns"), builder.use("column_index"))),
                    builder.let(
                        "has_got",
                        library.less(
                            builder.use("column_index"), library.length(builder.field(builder.use("cte_built"), "type"))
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
                                            builder.use("has_got"),
                                            library.call(
                                                "check_assignable_expr",
                                                builder.tuple(
                                                    library.call_method(context, "errs"),
                                                    path_push(
                                                        library,
                                                        builder.use("cte_path"),
                                                        "Select return ",
                                                        library.to_string(builder.use("column_index")),
                                                    ),
                                                    builder.use("wanted_type"),
                                                    one_binding_type(
                                                        library,
                                                        got_type(builder.use("cte_built"), builder.use("column_index")),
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
                                        builder.use("has_got"),
                                        library.some(
                                            "type", got_type(builder.use("cte_built"), builder.use("column_index"))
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
                            library.push(
                                builder.use("fields"), cte_field(builder.use("column"), builder.use("known_type"))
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
                tokens_push(library, builder.use("out"), builder.field(builder.use("cte_built"), "sql")),
                tokens_push(library, builder.use("out"), ")"),
            ),
            library.return_value(text(library, builder.use("out"))),
        ]

    library.function("with_build", ("tup", "query_context", ("list", "str"), "with"), "str", with_build)

    # every scope entry made optional (a right join)
    library.function(
        "scope_option_all",
        "scope",
        None,
        lambda: [
            builder.let("entries", library.accessor(builder.use("arg"), "entries")),
            library.range_(
                library.length(builder.use("entries")),
                "entry_index",
                builder.let("entry", library.get(builder.use("entries"), builder.use("entry_index"))),
                library.list_set(
                    builder.use("entries"),
                    builder.use("entry_index"),
                    library.make_record(
                        "binding_type",
                        entry("binding", builder.field(builder.use("entry"), "binding")),
                        entry(
                            "type",
                            mariadb_expr.with_optional(
                                library, builder.field(builder.use("entry"), "type"), library.true()
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )


# ---- select.rs, select_body.rs


def declare_select(library):
    builder = library.builder

    def optional_binding_type(binding_type):
        return library.make_record(
            "binding_type",
            entry("binding", builder.field(binding_type, "binding")),
            entry("type", mariadb_expr.with_optional(library, builder.field(binding_type, "type"), library.true())),
        )

    def build_joins():
        context, path, joins, scope = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )
        condition = builder.field(builder.use("join"), "condition")
        join_type = builder.field(builder.use("join"), "type")
        source_types = builder.field(builder.use("source_built"), "type")

        def visible_left(name):
            """The first scope key named `name` of a table, not hidden."""
            return first_where(
                library,
                library.accessor(scope, "entries"),
                "scope_entry",
                library.and_(
                    library.equal(builder.field(builder.use("scope_entry"), "binding", "id"), name),
                    library.not_(
                        library.equal(
                            builder.field(builder.use("scope_entry"), "binding", "table_id"), library.string("")
                        )
                    ),
                    library.not_(
                        contains(
                            library,
                            builder.use("hidden"),
                            lambda element: element,
                            binding_key(library, builder.field(builder.use("scope_entry"), "binding")),
                        )
                    ),
                ),
                builder.field(builder.use("scope_entry"), "binding"),
                "binding",
            )

        def merged(column, left, right):
            return library.push(
                builder.use("merged"),
                library.make_record("merged_col", entry("col", column), entry("left", left), entry("right", right)),
            )

        return [
            builder.let("out", new_tokens(library)),
            builder.let("hidden", library.new_list("str")),
            counted(
                library,
                "join_index",
                joins,
                "join",
                builder.let(
                    "join_path", path_push(library, path, "Join ", library.to_string(builder.use("join_index")))
                ),
                builder.let(
                    "natural",
                    library.match(
                        condition,
                        "join_condition",
                        [("some", library.is_tag(builder.use("join_condition"), ["natural"]))],
                        library.false(),
                    ),
                ),
                library.if_(
                    library.is_tag(join_type, ["comma"]),
                    library.each(
                        library.accessor(scope, "entries"),
                        "scope_entry",
                        library.push(
                            builder.use("hidden"),
                            binding_key(library, builder.field(builder.use("scope_entry"), "binding")),
                        ),
                    ),
                ),
                library.if_(
                    builder.use("natural"),
                    library.if_(
                        library.is_tag(join_type, ["comma", "cross"]),
                        context_error(
                            library, context, builder.use("join_path"), "Natural joins can't be comma or cross joins"
                        ),
                    ),
                    tokens_push(library, builder.use("out"), "natural"),
                ),
                tokens_push(
                    library,
                    builder.use("out"),
                    library.match(
                        join_type,
                        "_",
                        [
                            ("comma", library.string(",")),
                            (
                                "inner",
                                library.if_value(
                                    builder.use("natural"), library.string("join"), library.string("inner join")
                                ),
                            ),
                            ("left", library.string("left join")),
                            ("right", library.string("right join")),
                            ("cross", library.string("cross join")),
                        ],
                    ),
                ),
                library.if_(
                    library.and_(
                        library.is_tag(join_type, ["left", "right"]), library.not_(library.is_some(condition))
                    ),
                    context_error(
                        library,
                        context,
                        builder.use("join_path"),
                        "MariaDB requires `on` or `using` for left and right joins",
                    ),
                ),
                builder.let(
                    "source_built",
                    library.call(
                        "named_source_build",
                        builder.tuple(context, builder.use("join_path"), builder.field(builder.use("join"), "source")),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("source_built"), "sql")),
                builder.let("merged", library.new_list("merged_col")),
                builder.match_of(
                    condition,
                    "join_condition",
                    builder.sequence(),
                    (
                        "some",
                        builder.match_of(
                            builder.use("join_condition"),
                            "condition_payload",
                            builder.sequence(),
                            (
                                "using",
                                library.each(
                                    builder.use("condition_payload"),
                                    "column",
                                    builder.let("left", visible_left(builder.use("column"))),
                                    builder.let(
                                        "right",
                                        first_where(
                                            library,
                                            source_types,
                                            "right_entry",
                                            library.equal(
                                                builder.field(builder.use("right_entry"), "binding", "id"),
                                                builder.use("column"),
                                            ),
                                            builder.field(builder.use("right_entry"), "binding"),
                                            "binding",
                                        ),
                                    ),
                                    builder.match_of(
                                        builder.use("left"),
                                        "left_binding",
                                        None,
                                        (
                                            "none",
                                            context_error(
                                                library,
                                                context,
                                                builder.use("join_path"),
                                                "Join `using` column ",
                                                builder.use("column"),
                                                " isn't in any table on the left",
                                            ),
                                        ),
                                        (
                                            "some",
                                            builder.match_of(
                                                builder.use("right"),
                                                "right_binding",
                                                None,
                                                (
                                                    "none",
                                                    context_error(
                                                        library,
                                                        context,
                                                        builder.use("join_path"),
                                                        "Join `using` column ",
                                                        builder.use("column"),
                                                        " isn't in the joined table",
                                                    ),
                                                ),
                                                (
                                                    "some",
                                                    merged(
                                                        builder.use("column"),
                                                        builder.use("left_binding"),
                                                        builder.use("right_binding"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "natural",
                                library.each(
                                    source_types,
                                    "right_entry",
                                    builder.match_of(
                                        visible_left(builder.field(builder.use("right_entry"), "binding", "id")),
                                        "left_binding",
                                        None,
                                        ("none", builder.sequence()),
                                        (
                                            "some",
                                            merged(
                                                builder.field(builder.use("right_entry"), "binding", "id"),
                                                builder.use("left_binding"),
                                                builder.field(builder.use("right_entry"), "binding"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    join_type,
                    "_",
                    None,
                    *[
                        (
                            kind,
                            library.each(
                                source_types,
                                "source_entry",
                                put(
                                    library,
                                    scope,
                                    builder.field(builder.use("source_entry"), "binding"),
                                    builder.field(builder.use("source_entry"), "type"),
                                ),
                            ),
                        )
                        for kind in ["comma", "inner", "cross"]
                    ],
                    (
                        "left",
                        library.each(
                            source_types,
                            "source_entry",
                            put(
                                library,
                                scope,
                                builder.field(builder.use("source_entry"), "binding"),
                                builder.field(optional_binding_type(builder.use("source_entry")), "type"),
                            ),
                        ),
                    ),
                    (
                        "right",
                        builder.sequence(
                            library.call("scope_option_all", scope),
                            library.each(
                                source_types,
                                "source_entry",
                                put(
                                    library,
                                    scope,
                                    builder.field(builder.use("source_entry"), "binding"),
                                    builder.field(builder.use("source_entry"), "type"),
                                ),
                            ),
                        ),
                    ),
                ),
                library.each(
                    builder.use("merged"),
                    "merged_column",
                    builder.match_of(
                        library.call(
                            "scope_get",
                            builder.tuple(
                                scope,
                                library.if_value(
                                    library.is_tag(join_type, ["right"]),
                                    builder.field(builder.use("merged_column"), "right"),
                                    builder.field(builder.use("merged_column"), "left"),
                                ),
                            ),
                        ),
                        "merged_type",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            put(
                                library,
                                scope,
                                make_binding(
                                    library, builder.field(builder.use("merged_column"), "col"), library.string("")
                                ),
                                builder.use("merged_type"),
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    condition,
                    "join_condition",
                    builder.sequence(),
                    (
                        "some",
                        builder.match_of(
                            builder.use("join_condition"),
                            "condition_payload",
                            builder.sequence(),
                            (
                                "on",
                                builder.sequence(
                                    tokens_push(library, builder.use("out"), "on"),
                                    builder.let("on_scope", library.call("scope_new")),
                                    library.each(
                                        library.accessor(scope, "entries"),
                                        "scope_entry",
                                        library.if_(
                                            library.not_(
                                                contains(
                                                    library,
                                                    builder.use("hidden"),
                                                    lambda element: element,
                                                    binding_key(
                                                        library, builder.field(builder.use("scope_entry"), "binding")
                                                    ),
                                                )
                                            ),
                                            put(
                                                library,
                                                builder.use("on_scope"),
                                                builder.field(builder.use("scope_entry"), "binding"),
                                                builder.field(builder.use("scope_entry"), "type"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "on_built",
                                        build(
                                            library,
                                            context,
                                            path_push(library, builder.use("join_path"), "On"),
                                            builder.use("on_scope"),
                                            builder.use("condition_payload"),
                                        ),
                                    ),
                                    library.call(
                                        "check_bool",
                                        builder.tuple(
                                            context,
                                            builder.use("join_path"),
                                            builder.field(builder.use("on_built"), "type"),
                                        ),
                                    ),
                                    tokens_push(
                                        library, builder.use("out"), builder.field(builder.use("on_built"), "sql")
                                    ),
                                ),
                            ),
                            (
                                "using",
                                builder.sequence(
                                    tokens_push(library, builder.use("out"), "using ("),
                                    counted(
                                        library,
                                        "using_index",
                                        builder.use("condition_payload"),
                                        "using_column",
                                        comma(library, builder.use("out"), builder.use("using_index")),
                                        tokens_push_identifier(
                                            library, builder.use("out"), builder.use("using_column")
                                        ),
                                    ),
                                    tokens_push(library, builder.use("out"), ")"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.return_value(text(library, builder.use("out"))),
        ]

    library.function(
        "joins_build", ("tup", "query_context", ("list", "str"), ("list", "join"), "scope"), "str", build_joins
    )

    def unnest_case():
        context, path = library.argument_element(0), library.argument_element(1)
        json_source = builder.use("source_payload")
        return library.block_value(
            builder.let("unnest_path", path_push(library, path, "Unnest (", builder.field(json_source, "param"), ")")),
            builder.match_of(
                builder.field(library.argument_element(2), "alias"),
                "given_alias",
                None,
                (
                    "none",
                    builder.sequence(
                        context_error(
                            library,
                            context,
                            builder.use("unnest_path"),
                            "MariaDB requires derived tables to have an alias",
                        ),
                        library.return_value(empty_built(library)),
                    ),
                ),
                ("some", builder.sequence()),
            ),
            builder.let(
                "unnest_alias", library.unwrap(builder.field(library.argument_element(2), "alias"), "unnest alias")
            ),
            library.if_(
                library.not_(
                    library.call(
                        "list_param_values",
                        builder.tuple(
                            context,
                            builder.use("unnest_path"),
                            builder.field(json_source, "param"),
                            builder.field(json_source, "types"),
                        ),
                    )
                ),
                library.return_value(empty_built(library)),
            ),
            builder.let("unnest_types", library.new_list("type")),
            library.each(
                builder.field(json_source, "types"),
                "unnest_type",
                library.push(builder.use("unnest_types"), builder.use("unnest_type")),
            ),
            builder.let("names", library.new_list("str")),
            library.if_else(
                library.equal(library.length(builder.use("unnest_types")), library.int_(1)),
                [library.push(builder.use("names"), builder.use("unnest_alias"))],
                [
                    library.range_(
                        library.length(builder.use("unnest_types")),
                        "name_index",
                        library.push(builder.use("names"), library.string("unnest")),
                    )
                ],
            ),
            library.if_(
                builder.field(json_source, "with_ordinality"),
                library.push(builder.use("unnest_types"), simple(library, "i64")),
                library.push(builder.use("names"), library.string("ordinality")),
            ),
            library.if_(
                library.less(
                    library.length(builder.use("names")), library.length(builder.field(json_source, "columns"))
                ),
                context_error(
                    library,
                    context,
                    builder.use("unnest_path"),
                    "unnest has ",
                    library.to_string(library.length(builder.use("names"))),
                    " columns but ",
                    library.to_string(library.length(builder.field(json_source, "columns"))),
                    " aliases were given",
                ),
            ),
            library.range_(
                library.length(builder.use("names")),
                "name_index",
                library.if_(
                    library.less(builder.use("name_index"), library.length(builder.field(json_source, "columns"))),
                    library.list_set(
                        builder.use("names"),
                        builder.use("name_index"),
                        library.get(builder.field(json_source, "columns"), builder.use("name_index")),
                    ),
                ),
            ),
            builder.let("seen", library.new_list("str")),
            library.each(
                builder.use("names"),
                "name",
                library.if_else(
                    contains(library, builder.use("seen"), lambda element: element, builder.use("name")),
                    [
                        context_error(
                            library,
                            context,
                            builder.use("unnest_path"),
                            "unnest has multiple columns named ",
                            mariadb_expr.quoted(library, builder.use("name")),
                            ", give them column aliases",
                        )
                    ],
                    [library.push(builder.use("seen"), builder.use("name"))],
                ),
            ),
            builder.let(
                "argument_index",
                library.call_method(
                    context,
                    "push_query_arg",
                    library.variant(
                        "query_arg",
                        "table",
                        library.make_record(
                            "query_arg_table",
                            entry("name", builder.field(json_source, "param")),
                            entry(
                                "templates", library.call("list_param_templates", builder.field(json_source, "types"))
                            ),
                            entry("names", builder.use("names")),
                            entry("with_ordinality", builder.field(json_source, "with_ordinality")),
                        ),
                    ),
                ),
            ),
            tokens_push(
                library,
                builder.use("out"),
                library.concatenate(MARKER, "T", library.to_string(builder.use("argument_index")), MARKER),
            ),
            builder.let("unnest_fields", library.new_list("binding_type")),
            library.range_(
                library.length(builder.use("names")),
                "name_index",
                library.push(
                    builder.use("unnest_fields"),
                    library.make_record(
                        "binding_type",
                        entry(
                            "binding",
                            make_binding(
                                library,
                                library.get(builder.use("names"), builder.use("name_index")),
                                library.string(""),
                            ),
                        ),
                        entry("type", library.get(builder.use("unnest_types"), builder.use("name_index"))),
                    ),
                ),
            ),
            builder.use("unnest_fields"),
        )

    def named_source_build():
        context, path, source = library.argument_element(0), library.argument_element(1), library.argument_element(2)
        return [
            builder.let("out", new_tokens(library)),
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
                    "source_payload",
                    [
                        (
                            "subsel",
                            library.block_value(
                                library.if_(
                                    library.not_(library.is_some(builder.field(source, "alias"))),
                                    context_error(
                                        library, context, path, "MariaDB requires derived tables to have an alias"
                                    ),
                                ),
                                builder.let(
                                    "select_built",
                                    library.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("source_payload"),
                                            context,
                                            path_push(library, path, "From subselect"),
                                            library.variant("res_count", "many"),
                                        ),
                                    ),
                                ),
                                tokens_push(library, builder.use("out"), "("),
                                tokens_push(
                                    library, builder.use("out"), builder.field(builder.use("select_built"), "sql")
                                ),
                                tokens_push(library, builder.use("out"), ")"),
                                builder.field(builder.use("select_built"), "type"),
                            ),
                        ),
                        (
                            "table",
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, context, builder.use("source_payload"))),
                                    context_error(
                                        library,
                                        context,
                                        path_push(library, path, "From"),
                                        "No table with id ",
                                        table_ref_debug(library, builder.use("source_payload")),
                                        " in version",
                                    ),
                                    library.return_value(empty_built(library)),
                                ),
                                builder.let("info", lookup_table(library, context, builder.use("source_payload"))),
                                tokens_push_identifier(
                                    library, builder.use("out"), library.accessor(builder.use("info"), "sql_name")
                                ),
                                builder.let("table_fields", library.new_list("binding_type")),
                                library.each(
                                    library.accessor(builder.use("info"), "fields"),
                                    "table_field",
                                    library.push(
                                        builder.use("table_fields"),
                                        library.make_record(
                                            "binding_type",
                                            entry(
                                                "binding",
                                                make_binding(
                                                    library,
                                                    builder.field(builder.use("table_field"), "field_id"),
                                                    builder.use("source_payload"),
                                                ),
                                            ),
                                            entry("type", builder.field(builder.use("table_field"), "type")),
                                        ),
                                    ),
                                ),
                                builder.use("table_fields"),
                            ),
                        ),
                        ("empty", library.new_list("binding_type")),
                        ("unnest", unnest_case()),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(source, "alias"),
                "alias",
                None,
                (
                    "none",
                    library.return_value(built(library, builder.use("fields"), text(library, builder.use("out")))),
                ),
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "as"),
                        tokens_push_identifier(library, builder.use("out"), builder.use("alias")),
                        library.if_(
                            library.is_tag(builder.field(source, "source"), ["table"]),
                            builder.call_method(
                                library.accessor(context, "table_aliases"),
                                "put",
                                builder.tuple(builder.use("alias"), builder.use("table_key")),
                            ),
                        ),
                        builder.let("aliased", library.new_list("binding_type")),
                        library.each(
                            builder.use("fields"),
                            "source_field",
                            library.push(
                                builder.use("aliased"),
                                library.make_record(
                                    "binding_type",
                                    entry(
                                        "binding",
                                        make_binding(
                                            library,
                                            builder.field(builder.use("source_field"), "binding", "id"),
                                            builder.use("alias"),
                                        ),
                                    ),
                                    entry("type", builder.field(builder.use("source_field"), "type")),
                                ),
                            ),
                        ),
                        library.return_value(built(library, builder.use("aliased"), text(library, builder.use("out")))),
                    ),
                ),
            ),
        ]

    library.function(
        "named_source_build", ("tup", "query_context", ("list", "str"), "named_source"), "built", named_source_build
    )

    def limit_offset(query, context, path, out, scope, getter, select):
        """`limit`/`offset`: the select checks the limit type, the select body compares with i64."""
        statements = []
        for clause, label in [("limit", "limit" if select else "Limit"), ("offset", "offset" if select else "Offset")]:
            if select:
                check = library.call(
                    "check_limit_type",
                    builder.tuple(
                        context, builder.use("clause_path"), builder.field(builder.use("clause_built"), "type")
                    ),
                )
            else:
                check = library.drop(
                    library.call(
                        "check_general_same",
                        builder.tuple(
                            context,
                            builder.use("clause_path"),
                            builder.field(builder.use("clause_built"), "type"),
                            one_binding_type(library, simple(library, "i64")),
                        ),
                    )
                )
            statements.append(
                builder.match_of(
                    getter(clause),
                    "clause_expr",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            library.call("check_limit_arg", builder.tuple(context, path, builder.use("clause_expr"))),
                            tokens_push(library, out, clause),
                            builder.let("clause_path", path_push(library, path, label)),
                            builder.let(
                                "clause_built",
                                build(library, context, builder.use("clause_path"), scope, builder.use("clause_expr")),
                            ),
                            check,
                            tokens_push(library, out, builder.field(builder.use("clause_built"), "sql")),
                            *(
                                [
                                    library.if_(
                                        library.not_(library.is_some(getter("limit"))),
                                        tokens_push(library, out, "rows"),
                                    )
                                ]
                                if clause == "offset"
                                else []
                            ),
                        ),
                    ),
                )
            )
        return statements

    def select_build():
        query, context, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )

        def getter(field):
            return library.accessor(query, "get_" + field)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let(
                "with_text",
                library.match(
                    getter("with"),
                    "with_clause",
                    [
                        (
                            "some",
                            library.some(
                                "str",
                                library.call("with_build", builder.tuple(context, path, builder.use("with_clause"))),
                            ),
                        )
                    ],
                    library.none("str"),
                ),
            ),
            builder.let("out", new_tokens(library)),
            builder.let("scope", library.call("scope_new")),
            library.cell("out_type", library.new_list("binding_type")),
            builder.match_of(
                getter("first"),
                "first",
                None,
                (
                    "some",
                    builder.sequence(
                        library.if_(
                            library.or_(
                                library.not_(library.is_tag(builder.field(getter("table"), "source"), ["empty"])),
                                library.less(library.int_(0), library.length(getter("returning"))),
                            ),
                            context_error(
                                library,
                                context,
                                path,
                                "A select with a first query can't have its own source or outputs",
                            ),
                        ),
                        builder.let(
                            "first_built",
                            library.call(
                                "select_build",
                                builder.tuple(
                                    builder.use("first"),
                                    context,
                                    path_push(library, path, "First"),
                                    library.variant("res_count", "many"),
                                ),
                            ),
                        ),
                        tokens_push(library, out, "("),
                        tokens_push(library, out, builder.field(builder.use("first_built"), "sql")),
                        tokens_push(library, out, ")"),
                        library.cell_set("out_type", builder.field(builder.use("first_built"), "type")),
                    ),
                ),
                (
                    "none",
                    builder.sequence(
                        builder.let(
                            "source_built",
                            library.call("named_source_build", builder.tuple(context, path, getter("table"))),
                        ),
                        library.each(
                            builder.field(builder.use("source_built"), "type"),
                            "source_field",
                            put(
                                library,
                                scope,
                                builder.field(builder.use("source_field"), "binding"),
                                builder.field(builder.use("source_field"), "type"),
                            ),
                        ),
                        builder.let(
                            "joins", library.call("joins_build", builder.tuple(context, path, getter("join"), scope))
                        ),
                        tokens_push(library, out, "select"),
                        library.if_(getter("distinct"), tokens_push(library, out, "distinct")),
                        library.if_(
                            library.equal(library.length(getter("returning")), library.int_(0)),
                            context_error(
                                library, context, path, "Select must have at least one output, but outputs are empty"
                            ),
                        ),
                        library.cell_set(
                            "out_type",
                            library.call(
                                "returning_values_build",
                                builder.tuple(context, path, scope, out, getter("returning"), result_count),
                            ),
                        ),
                        library.if_(
                            library.not_(library.is_tag(builder.field(getter("table"), "source"), ["empty"])),
                            tokens_push(library, out, "from"),
                            tokens_push(library, out, builder.field(builder.use("source_built"), "sql")),
                            tokens_push(library, out, builder.use("joins")),
                        ),
                        where_clause(library, out, context, path, getter("where_"), scope),
                        *group_scope(library, scope, library.cell_value("out_type")),
                        group_having(library, out, context, path, getter("group"), getter("having")),
                        library.if_(
                            library.less(library.int_(0), library.length(getter("windows"))),
                            tokens_push(library, out, "window"),
                            counted(
                                library,
                                "window_index",
                                getter("windows"),
                                "named_window",
                                comma(library, out, builder.use("window_index")),
                                builder.let(
                                    "window_sql",
                                    library.call(
                                        "window_spec_build",
                                        builder.tuple(
                                            context,
                                            path_push(
                                                library,
                                                path,
                                                "Window ",
                                                builder.field(builder.use("named_window"), "name"),
                                            ),
                                            scope,
                                            builder.field(builder.use("named_window"), "spec"),
                                        ),
                                    ),
                                ),
                                tokens_push_identifier(
                                    library, out, builder.field(builder.use("named_window"), "name")
                                ),
                                tokens_push(library, out, "as ("),
                                tokens_push(library, out, builder.use("window_sql")),
                                tokens_push(library, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("order_scope", library.call("scope_clone", scope)),
            library.each(
                library.cell_value("out_type"),
                "output_binding",
                library.if_(
                    library.not_(
                        library.equal(builder.field(builder.use("output_binding"), "binding", "id"), library.string(""))
                    ),
                    put(
                        library,
                        builder.use("order_scope"),
                        make_binding(
                            library, builder.field(builder.use("output_binding"), "binding", "id"), library.string("")
                        ),
                        builder.field(builder.use("output_binding"), "type"),
                    ),
                ),
            ),
            junctions_clause(library, out, context, path, getter("junctions")),
            order_clause(library, out, context, path, getter("order"), builder.use("order_scope")),
            *limit_offset(query, context, path, out, scope, getter, True),
            builder.match_of(
                getter("fetch"),
                "fetch",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        library.if_(
                            library.is_some(getter("limit")),
                            context_error(library, context, path, "A select can't have both `limit` and `fetch`"),
                        ),
                        library.if_(
                            library.and_(
                                builder.field(builder.use("fetch"), "with_ties"),
                                library.equal(library.length(getter("order")), library.int_(0)),
                            ),
                            context_error(library, context, path, "`fetch ... with ties` requires `order by`"),
                        ),
                        tokens_push(library, out, "fetch first"),
                        builder.match_of(
                            builder.field(builder.use("fetch"), "quantity"),
                            "fetch_quantity",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(
                                    library.call(
                                        "check_limit_arg", builder.tuple(context, path, builder.use("fetch_quantity"))
                                    ),
                                    builder.let("fetch_path", path_push(library, path, "Fetch")),
                                    builder.let(
                                        "fetch_built",
                                        build(
                                            library,
                                            context,
                                            builder.use("fetch_path"),
                                            scope,
                                            builder.use("fetch_quantity"),
                                        ),
                                    ),
                                    library.call(
                                        "check_limit_type",
                                        builder.tuple(
                                            context,
                                            builder.use("fetch_path"),
                                            builder.field(builder.use("fetch_built"), "type"),
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("fetch_built"), "sql")),
                                ),
                            ),
                        ),
                        tokens_push(
                            library,
                            out,
                            library.if_value(
                                builder.field(builder.use("fetch"), "with_ties"),
                                library.string("rows with ties"),
                                library.string("rows only"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                getter("lock"),
                "lock",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        out,
                        library.match(builder.use("lock"), "_", [(tag, library.string(sql)) for tag, sql in LOCKS]),
                    ),
                ),
            ),
            builder.match_of(
                builder.use("with_text"),
                "with_sql",
                None,
                ("none", library.return_value(built(library, library.cell_value("out_type"), text(library, out)))),
                (
                    "some",
                    builder.sequence(
                        builder.let("wrapped", new_tokens(library)),
                        tokens_push(library, builder.use("wrapped"), builder.use("with_sql")),
                        tokens_push(library, builder.use("wrapped"), text(library, out)),
                        library.return_value(
                            built(library, library.cell_value("out_type"), text(library, builder.use("wrapped")))
                        ),
                    ),
                ),
            ),
        ]

    library.function(
        "select_build", ("tup", "select", "query_context", ("list", "str"), "res_count"), "built", select_build
    )
    # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`
    library.function(
        "select_computed",
        "select",
        "bool",
        lambda: [
            library.return_value(
                library.and_(
                    library.equal(
                        library.length(library.accessor(builder.use("arg"), "get_returning")), library.int_(1)
                    ),
                    library.call(
                        "is_computed",
                        builder.field(
                            library.get(library.accessor(builder.use("arg"), "get_returning"), library.int_(0)), "e"
                        ),
                    ),
                )
            )
        ],
    )

    def select_body_build_internal():
        query, context, inject, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
            library.argument_element(4),
        )

        def getter(field):
            return library.accessor(query, "get_" + field)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let(
                "source_built", library.call("named_source_build", builder.tuple(context, path, getter("table")))
            ),
            builder.let("scope", library.call("scope_clone", inject)),
            library.each(
                builder.field(builder.use("source_built"), "type"),
                "source_field",
                put(
                    library,
                    scope,
                    builder.field(builder.use("source_field"), "binding"),
                    builder.field(builder.use("source_field"), "type"),
                ),
            ),
            builder.let("joins", library.call("joins_build", builder.tuple(context, path, getter("join"), scope))),
            builder.let("out", new_tokens(library)),
            tokens_push(library, out, "select"),
            library.if_(getter("distinct"), tokens_push(library, out, "distinct")),
            library.if_(
                library.equal(library.length(getter("returning")), library.int_(0)),
                context_error(library, context, path, "Select must have at least one output, but outputs are empty"),
            ),
            library.cell(
                "out_type",
                library.call(
                    "returning_values_build",
                    builder.tuple(context, path, scope, out, getter("returning"), result_count),
                ),
            ),
            tokens_push(library, out, "from"),
            tokens_push(library, out, builder.field(builder.use("source_built"), "sql")),
            tokens_push(library, out, builder.use("joins")),
            where_clause(library, out, context, path, getter("where_"), scope),
            *group_scope(library, scope, library.cell_value("out_type")),
            group_having(library, out, context, path, getter("group"), getter("having")),
            order_clause(library, out, context, path, getter("order"), scope),
            *limit_offset(query, context, path, out, scope, getter, False),
            builder.let(
                "out_wrapped",
                library.if_value(
                    library.and_(
                        library.less(library.int_(0), library.length(getter("junctions"))),
                        library.or_(
                            library.less(library.int_(0), library.length(getter("order"))),
                            library.is_some(getter("limit")),
                            library.is_some(getter("offset")),
                        ),
                    ),
                    library.block_value(
                        builder.let("wrapped", new_tokens(library)),
                        tokens_push(library, builder.use("wrapped"), "("),
                        tokens_push(library, builder.use("wrapped"), text(library, out)),
                        tokens_push(library, builder.use("wrapped"), ")"),
                        builder.use("wrapped"),
                    ),
                    out,
                ),
            ),
            junctions_clause(library, builder.use("out_wrapped"), context, path, getter("junctions")),
            library.return_value(
                built(library, library.cell_value("out_type"), text(library, builder.use("out_wrapped")))
            ),
        ]

    library.function(
        "select_body_build_internal",
        ("tup", "select_body", "query_context", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )


# ---- insert.rs, update.rs, delete.rs


def declare_statements(library):
    builder = library.builder

    def field_reference_key(field_reference):
        return library.concatenate(
            builder.field(field_reference, "table_id"), SEPARATOR, builder.field(field_reference, "field_id")
        )

    def table_scope(alias):
        """`scope`: the table's fields, bound under `alias` (an opt str expr) when given."""
        table_key = library.accessor(library.argument_element(0), "get_table")
        return [
            builder.let("scope", library.call("scope_new")),
            library.each(
                library.accessor(builder.use("info"), "fields"),
                "table_field",
                put(
                    library,
                    builder.use("scope"),
                    make_binding(
                        library,
                        builder.field(builder.use("table_field"), "field_id"),
                        (
                            table_key
                            if alias is None
                            else library.match(alias, "alias", [("some", builder.use("alias"))], table_key)
                        ),
                    ),
                    builder.field(builder.use("table_field"), "type"),
                ),
            ),
        ]

    def missing_check(context, path, seen):
        """Errors for the table's non-optional fields without a default not in `seen` (field ref keys)."""
        return library.each(
            library.accessor(builder.use("info"), "fields"),
            "table_field",
            builder.let(
                "table_field_reference",
                library.make_record(
                    "field_ref",
                    entry("field_id", builder.field(builder.use("table_field"), "field_id")),
                    entry("table_id", builder.use("table_key")),
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(builder.field(builder.use("table_field"), "type", "opt")),
                    library.not_(builder.field(builder.use("table_field"), "has_default")),
                    library.not_(
                        contains(
                            library,
                            seen,
                            lambda element: element,
                            field_reference_key(builder.use("table_field_reference")),
                        )
                    ),
                ),
                context_error(
                    library,
                    context,
                    path,
                    "Field ",
                    field_ref_debug(library, builder.use("table_field_reference")),
                    " is a non-optional field but is missing in insert",
                ),
            ),
        )

    def insert_build():
        query, context, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )

        def getter(field):
            return library.accessor(query, "get_" + field)

        out = builder.use("out")

        def table_field(field):
            return library.call("table_field_of", builder.tuple(builder.use("table_key"), builder.use("info"), field))

        def unknown_field(field):
            return context_error(
                library,
                context,
                path,
                "Unknown field ",
                field_ref_debug(library, field),
                " for insert into ",
                table_ref_debug(library, getter("table")),
            )

        return [
            unknown_table(library, "insert"),
            builder.let("info", lookup_table(library, context, getter("table"))),
            builder.let("table_key", getter("table")),
            *table_scope(None),
            builder.let("out", new_tokens(library)),
            builder.match_of(
                getter("on_conflict"),
                "on_conflict",
                None,
                (
                    "some",
                    builder.match_of(
                        builder.use("on_conflict"),
                        "_",
                        None,
                        (
                            "replace",
                            builder.sequence(
                                library.if_(
                                    getter("ignore"),
                                    context_error(library, context, path, "`replace` can't be used with `ignore`"),
                                ),
                                tokens_push(library, out, "replace"),
                            ),
                        ),
                        (
                            "duplicate_key_update",
                            builder.sequence(
                                tokens_push(library, out, "insert"),
                                library.if_(getter("ignore"), tokens_push(library, out, "ignore")),
                            ),
                        ),
                    ),
                ),
                (
                    "none",
                    builder.sequence(
                        tokens_push(library, out, "insert"),
                        library.if_(getter("ignore"), tokens_push(library, out, "ignore")),
                    ),
                ),
            ),
            tokens_push(library, out, "into"),
            tokens_push_identifier(library, out, library.accessor(builder.use("info"), "sql_name")),
            builder.let("columns", library.new_list("field_ref")),
            builder.let("rows", library.new_list(("list", "expr"))),
            builder.match_of(
                getter("source"),
                "source",
                None,
                (
                    "values",
                    builder.sequence(
                        builder.let("row", library.new_list("expr")),
                        library.each(
                            builder.use("source"),
                            "set_pair",
                            library.push(builder.use("columns"), builder.field(builder.use("set_pair"), "field")),
                            library.push(builder.use("row"), builder.field(builder.use("set_pair"), "value")),
                        ),
                        library.push(builder.use("rows"), builder.use("row")),
                    ),
                ),
                (
                    "rows",
                    builder.sequence(
                        library.each(
                            builder.field(builder.use("source"), "columns"),
                            "source_column",
                            library.push(builder.use("columns"), builder.use("source_column")),
                        ),
                        library.each(
                            builder.field(builder.use("source"), "rows"),
                            "source_row",
                            library.push(builder.use("rows"), builder.use("source_row")),
                        ),
                    ),
                ),
                (
                    "select",
                    builder.sequence(
                        builder.let("select_columns", builder.field(builder.use("source"), "columns")),
                        builder.let("seen", library.new_list("str")),
                        library.each(
                            builder.use("select_columns"),
                            "select_column",
                            library.if_else(
                                contains(
                                    library,
                                    builder.use("seen"),
                                    lambda element: element,
                                    field_reference_key(builder.use("select_column")),
                                ),
                                [
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Duplicate field ",
                                        field_ref_debug(library, builder.use("select_column")),
                                        " in insert",
                                    )
                                ],
                                [library.push(builder.use("seen"), field_reference_key(builder.use("select_column")))],
                            ),
                        ),
                        missing_check(context, path, builder.use("seen")),
                        tokens_push(library, out, "("),
                        library.cell("good", library.true()),
                        counted(
                            library,
                            "column_index",
                            builder.use("select_columns"),
                            "select_column",
                            comma(library, out, builder.use("column_index")),
                            builder.match_of(
                                table_field(builder.use("select_column")),
                                "field_info",
                                None,
                                (
                                    "none",
                                    builder.sequence(
                                        unknown_field(builder.use("select_column")),
                                        library.cell_set("good", library.false()),
                                    ),
                                ),
                                (
                                    "some",
                                    tokens_push_identifier(
                                        library, out, builder.field(builder.use("field_info"), "sql_name")
                                    ),
                                ),
                            ),
                        ),
                        tokens_push(library, out, ")"),
                        builder.let("source_select", builder.field(builder.use("source"), "select")),
                        builder.let(
                            "select_built",
                            library.call(
                                "select_build",
                                builder.tuple(
                                    builder.use("source_select"),
                                    context,
                                    path_push(library, path, "Insert select"),
                                    library.variant("res_count", "many"),
                                ),
                            ),
                        ),
                        library.if_else(
                            library.not_(
                                library.equal(
                                    library.length(builder.field(builder.use("select_built"), "type")),
                                    library.length(builder.use("select_columns")),
                                )
                            ),
                            [
                                context_error(
                                    library,
                                    context,
                                    path,
                                    "Insert select returns ",
                                    library.to_string(
                                        library.length(builder.field(builder.use("select_built"), "type"))
                                    ),
                                    " columns but ",
                                    library.to_string(library.length(builder.use("select_columns"))),
                                    " columns were specified",
                                )
                            ],
                            [
                                library.if_(
                                    library.cell_value("good"),
                                    library.range_(
                                        library.length(builder.field(builder.use("select_built"), "type")),
                                        "column_index",
                                        builder.let(
                                            "field_info",
                                            library.unwrap(
                                                table_field(
                                                    library.get(
                                                        builder.use("select_columns"), builder.use("column_index")
                                                    )
                                                ),
                                                "insert column",
                                            ),
                                        ),
                                        builder.let(
                                            "select_returning",
                                            library.accessor(builder.use("source_select"), "get_returning"),
                                        ),
                                        library.call(
                                            "check_assignable_expr",
                                            builder.tuple(
                                                library.call_method(context, "errs"),
                                                path,
                                                builder.field(builder.use("field_info"), "type"),
                                                one_binding_type(
                                                    library,
                                                    builder.field(
                                                        library.get(
                                                            builder.field(builder.use("select_built"), "type"),
                                                            builder.use("column_index"),
                                                        ),
                                                        "type",
                                                    ),
                                                ),
                                                library.if_value(
                                                    library.equal(
                                                        library.length(builder.use("select_returning")),
                                                        library.length(
                                                            builder.field(builder.use("select_built"), "type")
                                                        ),
                                                    ),
                                                    library.some(
                                                        "expr",
                                                        builder.field(
                                                            library.get(
                                                                builder.use("select_returning"),
                                                                builder.use("column_index"),
                                                            ),
                                                            "e",
                                                        ),
                                                    ),
                                                    library.none("expr"),
                                                ),
                                            ),
                                        ),
                                    ),
                                )
                            ],
                        ),
                        tokens_push(library, out, builder.field(builder.use("select_built"), "sql")),
                    ),
                ),
            ),
            library.if_(
                library.not_(library.is_tag(getter("source"), ["select"])),
                builder.let("inserting", library.new_list("str")),
                builder.let("column_infos", library.new_list("field_info")),
                builder.let("column_refs", library.new_list("field_ref")),
                library.each(
                    builder.use("columns"),
                    "column",
                    builder.match_of(
                        table_field(builder.use("column")),
                        "field_info",
                        None,
                        ("none", unknown_field(builder.use("column"))),
                        (
                            "some",
                            builder.sequence(
                                library.push(builder.use("column_infos"), builder.use("field_info")),
                                library.push(builder.use("column_refs"), builder.use("column")),
                                library.if_else(
                                    contains(
                                        library,
                                        builder.use("inserting"),
                                        lambda element: element,
                                        field_reference_key(builder.use("column")),
                                    ),
                                    [
                                        context_error(
                                            library,
                                            context,
                                            path,
                                            "Duplicate field ",
                                            field_ref_debug(library, builder.use("column")),
                                            " in insert",
                                        )
                                    ],
                                    [
                                        library.push(
                                            builder.use("inserting"), field_reference_key(builder.use("column"))
                                        )
                                    ],
                                ),
                            ),
                        ),
                    ),
                ),
                missing_check(context, path, builder.use("inserting")),
                library.if_(
                    library.equal(library.length(builder.use("column_infos")), library.length(builder.use("columns"))),
                    tokens_push(library, out, "("),
                    counted(
                        library,
                        "column_index",
                        builder.use("column_infos"),
                        "field_info",
                        comma(library, out, builder.use("column_index")),
                        tokens_push_identifier(library, out, builder.field(builder.use("field_info"), "sql_name")),
                    ),
                    tokens_push(library, out, ") values"),
                    counted(
                        library,
                        "row_index",
                        builder.use("rows"),
                        "row",
                        builder.module_builder.labeled(
                            "insert_row",
                            builder.sequence(
                                comma(library, out, builder.use("row_index")),
                                library.if_(
                                    library.not_(
                                        library.equal(
                                            library.length(builder.use("row")),
                                            library.length(builder.use("column_infos")),
                                        )
                                    ),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Insert row ",
                                        library.to_string(builder.use("row_index")),
                                        " has ",
                                        library.to_string(library.length(builder.use("row"))),
                                        " values but ",
                                        library.to_string(library.length(builder.use("column_infos"))),
                                        " columns were specified",
                                    ),
                                    builder.module_builder.return_label("insert_row"),
                                ),
                                tokens_push(library, out, "("),
                                library.range_(
                                    library.length(builder.use("row")),
                                    "value_index",
                                    comma(library, out, builder.use("value_index")),
                                    builder.let(
                                        "row_value", library.get(builder.use("row"), builder.use("value_index"))
                                    ),
                                    builder.let(
                                        "field_info",
                                        library.get(builder.use("column_infos"), builder.use("value_index")),
                                    ),
                                    builder.let(
                                        "value_path",
                                        path_push(
                                            library,
                                            path,
                                            "Insert row ",
                                            library.to_string(builder.use("row_index")),
                                            " value ",
                                            library.to_string(builder.use("value_index")),
                                            " (",
                                            field_ref_debug(
                                                library,
                                                library.get(builder.use("column_refs"), builder.use("value_index")),
                                            ),
                                            ")",
                                        ),
                                    ),
                                    builder.let(
                                        "value_built",
                                        build(
                                            library,
                                            context,
                                            builder.use("value_path"),
                                            builder.use("scope"),
                                            builder.use("row_value"),
                                        ),
                                    ),
                                    library.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            library.call_method(context, "errs"),
                                            builder.use("value_path"),
                                            builder.field(builder.use("field_info"), "type"),
                                            builder.field(builder.use("value_built"), "type"),
                                            library.some("expr", builder.use("row_value")),
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("value_built"), "sql")),
                                ),
                                tokens_push(library, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                getter("on_conflict"),
                "on_conflict",
                builder.sequence(),
                (
                    "some",
                    builder.match_of(
                        builder.use("on_conflict"),
                        "set",
                        builder.sequence(),
                        (
                            "duplicate_key_update",
                            builder.sequence(
                                tokens_push(library, out, "on duplicate key update"),
                                library.call_method(context, "set_in_duplicate_key_update", library.true()),
                                library.call(
                                    "set_build",
                                    builder.tuple(
                                        context, path, builder.use("scope"), out, builder.use("set"), library.false()
                                    ),
                                ),
                                library.call_method(context, "set_in_duplicate_key_update", library.false()),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("has_returning", library.less(library.int_(0), library.length(getter("returning")))),
            library.if_(
                library.and_(builder.use("has_returning"), library.is_tag(result_count, ["one"])),
                library.if_(
                    getter("ignore"),
                    context_error(
                        library,
                        context,
                        path,
                        "`insert ignore ... returning` returns no row when the insert is ignored, so the result must "
                        "be optional",
                    ),
                ),
                library.if_(
                    library.or_(
                        library.less(library.int_(1), library.length(builder.use("rows"))),
                        library.is_tag(getter("source"), ["select"]),
                    ),
                    context_error(
                        library,
                        context,
                        path,
                        "This insert can return more than one row, so the result count can't be one",
                    ),
                ),
            ),
            library.if_(
                library.and_(
                    builder.use("has_returning"),
                    library.is_tag(result_count, ["maybe_one"]),
                    library.less(library.int_(1), library.length(builder.use("rows"))),
                ),
                context_error(
                    library,
                    context,
                    path,
                    "This insert returns more than one row, so the result count can't be at most one",
                ),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_build",
                    builder.tuple(context, path, builder.use("scope"), out, getter("returning"), result_count),
                ),
            ),
            library.return_value(built(library, builder.use("out_type"), text(library, out))),
        ]

    library.function(
        "insert_build", ("tup", "insert", "query_context", ("list", "str"), "res_count"), "built", insert_build
    )

    def aliased(query, context):
        return [
            builder.let("info", lookup_table(library, context, library.accessor(query, "get_table"))),
            *table_scope(library.accessor(query, "get_alias")),
            builder.match_of(
                library.accessor(query, "get_alias"),
                "alias",
                builder.sequence(),
                (
                    "some",
                    builder.call_method(
                        library.accessor(context, "table_aliases"),
                        "put",
                        builder.tuple(builder.use("alias"), library.accessor(query, "get_table")),
                    ),
                ),
            ),
            builder.let(
                "joins",
                library.call(
                    "joins_build",
                    builder.tuple(
                        context, library.argument_element(2), library.accessor(query, "get_join"), builder.use("scope")
                    ),
                ),
            ),
        ]

    def update_build():
        query, context, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )
        out = builder.use("out")
        return [
            unknown_table(library, "update"),
            library.if_(
                library.not_(library.is_tag(result_count, ["none"])),
                context_error(
                    library,
                    context,
                    path,
                    "MariaDB doesn't support returning values from updates, but result count is ",
                    library.call("res_count_debug", result_count),
                ),
            ),
            *aliased(query, context),
            builder.let("out", new_tokens(library)),
            tokens_push(library, out, "update"),
            tokens_push_identifier(library, out, library.accessor(builder.use("info"), "sql_name")),
            builder.match_of(
                library.accessor(query, "get_alias"),
                "alias",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, out, "as"), tokens_push_identifier(library, out, builder.use("alias"))
                    ),
                ),
            ),
            tokens_push(library, out, builder.use("joins")),
            tokens_push(library, out, "set"),
            builder.let("values", library.new_list("set_pair")),
            library.each(
                library.accessor(query, "get_values"),
                "set_pair",
                library.push(
                    builder.use("values"),
                    builder.match_of(
                        library.accessor(query, "get_alias"),
                        "alias",
                        None,
                        ("none", builder.use("set_pair")),
                        (
                            "some",
                            library.if_value(
                                library.equal(
                                    builder.field(builder.use("set_pair"), "field", "table_id"),
                                    library.accessor(query, "get_table"),
                                ),
                                library.make_record(
                                    "set_pair",
                                    entry(
                                        "field",
                                        library.make_record(
                                            "field_ref",
                                            entry(
                                                "field_id", builder.field(builder.use("set_pair"), "field", "field_id")
                                            ),
                                            entry("table_id", builder.use("alias")),
                                        ),
                                    ),
                                    entry("value", builder.field(builder.use("set_pair"), "value")),
                                ),
                                builder.use("set_pair"),
                            ),
                        ),
                    ),
                ),
            ),
            library.call(
                "set_build",
                builder.tuple(context, path, builder.use("scope"), out, builder.use("values"), library.true()),
            ),
            where_clause(library, out, context, path, library.accessor(query, "get_where_"), builder.use("scope")),
            library.if_(
                library.and_(
                    library.less(library.int_(0), library.length(library.accessor(query, "get_join"))),
                    library.or_(
                        library.less(library.int_(0), library.length(library.accessor(query, "get_order"))),
                        library.is_some(library.accessor(query, "get_limit")),
                    ),
                ),
                context_error(
                    library, context, path, "MariaDB doesn't support `order by` or `limit` in updates with joins"
                ),
            ),
            library.call(
                "order_limit_build",
                builder.tuple(
                    context,
                    path,
                    builder.use("scope"),
                    out,
                    library.accessor(query, "get_order"),
                    library.accessor(query, "get_limit"),
                ),
            ),
            library.return_value(built(library, library.new_list("binding_type"), text(library, out))),
        ]

    library.function(
        "update_build", ("tup", "update", "query_context", ("list", "str"), "res_count"), "built", update_build
    )

    def delete_build():
        query, context, path, result_count = (
            library.argument_element(0),
            library.argument_element(1),
            library.argument_element(2),
            library.argument_element(3),
        )
        out = builder.use("out")

        def getter(field):
            return library.accessor(query, "get_" + field)

        return [
            unknown_table(library, "delete"),
            *aliased(query, context),
            builder.let("out", new_tokens(library)),
            library.if_else(
                library.or_(
                    library.is_some(getter("alias")),
                    library.less(library.int_(0), library.length(getter("join"))),
                    library.less(library.int_(0), library.length(getter("targets"))),
                ),
                [
                    library.if_(
                        library.or_(
                            library.less(library.int_(0), library.length(getter("order"))),
                            library.is_some(getter("limit")),
                            library.less(library.int_(0), library.length(getter("returning"))),
                        ),
                        context_error(
                            library,
                            context,
                            path,
                            "MariaDB doesn't support `order by`, `limit` or `returning` in deletes with joins or a "
                            "table alias",
                        ),
                    ),
                    tokens_push(library, out, "delete"),
                    library.if_else(
                        library.equal(library.length(getter("targets")), library.int_(0)),
                        [
                            tokens_push_identifier(
                                library,
                                out,
                                library.match(
                                    getter("alias"),
                                    "alias",
                                    [("some", builder.use("alias"))],
                                    library.accessor(builder.use("info"), "sql_name"),
                                ),
                            )
                        ],
                        [
                            counted(
                                library,
                                "target_index",
                                getter("targets"),
                                "target",
                                comma(library, out, builder.use("target_index")),
                                library.if_(
                                    library.and_(
                                        library.not_(
                                            builder.call_method(
                                                library.accessor(context, "table_aliases"), "has", builder.use("target")
                                            )
                                        ),
                                        library.not_(has_table(library, context, builder.use("target"))),
                                    ),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Delete target ",
                                        builder.use("target"),
                                        " isn't a table or alias in the query",
                                    ),
                                ),
                                tokens_push_identifier(library, out, builder.use("target")),
                            )
                        ],
                    ),
                    tokens_push(library, out, "from"),
                    tokens_push_identifier(library, out, library.accessor(builder.use("info"), "sql_name")),
                    builder.match_of(
                        getter("alias"),
                        "alias",
                        builder.sequence(),
                        (
                            "some",
                            builder.sequence(
                                tokens_push(library, out, "as"),
                                tokens_push_identifier(library, out, builder.use("alias")),
                            ),
                        ),
                    ),
                    tokens_push(library, out, builder.use("joins")),
                ],
                [
                    tokens_push(library, out, "delete from"),
                    tokens_push_identifier(library, out, library.accessor(builder.use("info"), "sql_name")),
                ],
            ),
            where_clause(library, out, context, path, getter("where_"), builder.use("scope")),
            library.call(
                "order_limit_build",
                builder.tuple(context, path, builder.use("scope"), out, getter("order"), getter("limit")),
            ),
            builder.let(
                "out_type",
                library.call(
                    "returning_build",
                    builder.tuple(context, path, builder.use("scope"), out, getter("returning"), result_count),
                ),
            ),
            library.return_value(built(library, builder.use("out_type"), text(library, out))),
        ]

    library.function(
        "delete_build", ("tup", "delete", "query_context", ("list", "str"), "res_count"), "built", delete_build
    )

    library.function(
        "query_body_build",
        ("tup", "query_body", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "query_body",
                    [
                        (
                            "select",
                            library.call(
                                "select_build",
                                builder.tuple(
                                    builder.use("query_body"),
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
                                    builder.use("query_body"),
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
                                    builder.use("query_body"),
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
                                    builder.use("query_body"),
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
                                    builder.use("query_body"),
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


def declare_builders(library):
    builder = library.builder

    def add_order(object_name):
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

    for object_name in ["select", "select_body"]:
        add_returns(library, object_name)
        add_order(object_name)
        setter(library, object_name, "where_", "where_", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "group", "group", ("list", "expr"))
        setter(library, object_name, "having", "having", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "limit", "limit", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "offset", "offset", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "distinct", "distinct", "bool")
        pusher(library, object_name, "join", "join", "join")
        pusher(library, object_name, "junction", "junctions", "junction")
    setter(library, "select", "with", "with", "with", lambda value: library.some("with", value))
    setter(library, "select", "fetch", "fetch", "select_fetch", lambda value: library.some("select_fetch", value))
    setter(library, "select", "first", "first", "select", lambda value: library.some("select", value))
    setter(library, "select", "lock", "lock", "select_lock", lambda value: library.some("select_lock", value))
    library.method(
        "select",
        "window",
        ("tup", "str", "window_spec"),
        None,
        lambda: [
            library.push(
                library.inner("windows"),
                library.make_record(
                    "named_window",
                    entry("name", library.argument_element(0)),
                    entry("spec", library.argument_element(1)),
                ),
            )
        ],
    )
    for object_name in ["insert", "delete"]:
        add_returns(library, object_name)
    setter(library, "insert", "ignore", "ignore", "()", lambda value: library.true())
    setter(
        library,
        "insert",
        "replace",
        "on_conflict",
        "()",
        lambda value: library.some("insert_conflict", library.variant("insert_conflict", "replace")),
    )

    setter(
        library,
        "insert",
        "on_duplicate_key_update",
        "on_conflict",
        ("list", ("tup", "field", "expr")),
        lambda value: library.some(
            "insert_conflict", library.variant("insert_conflict", "duplicate_key_update", set_pairs(library, value))
        ),
    )
    setter(
        library,
        "insert",
        "on_conflict",
        "on_conflict",
        "insert_conflict",
        lambda value: library.some("insert_conflict", value),
    )
    setter(library, "insert", "source", "source", "insert_source")
    for object_name in ["update", "delete"]:
        add_order(object_name)
        setter(library, object_name, "where_", "where_", "expr", lambda value: library.some("expr", value))
        setter(library, object_name, "alias", "alias", "str", lambda value: library.some("str", value))
        setter(library, object_name, "limit", "limit", "expr", lambda value: library.some("expr", value))
        pusher(library, object_name, "join", "join", "join")
    pusher(library, "delete", "target", "targets", "str")

    def table_source(table):
        return library.make_record(
            "named_source",
            entry("alias", library.some("str", library.accessor(table, "id"))),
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
        lambda: [library.return_value(new_select_body(table_source(builder.use("arg"))))],
    )
    library.function(
        "new_select_body_from",
        "named_source",
        "select_body",
        lambda: [library.return_value(new_select_body(builder.use("arg")))],
    )

    library.function(
        "new_insert",
        ("tup", "table", ("list", ("tup", "field", "expr"))),
        "insert",
        lambda: [
            *duplicate_check(library, "insert", "id"),
            library.return_value(
                library.new(
                    "insert",
                    entry("ignore", library.false()),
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
            *duplicate_check(library, "update", "id"),
            library.return_value(
                library.new(
                    "update",
                    entry("alias", library.none("str")),
                    entry("join", library.new_list("join")),
                    entry("limit", library.none("expr")),
                    entry("order", library.new_list("order_by")),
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
                    entry("join", library.new_list("join")),
                    entry("limit", library.none("expr")),
                    entry("order", library.new_list("order_by")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.accessor(builder.use("arg"), "id")),
                    entry("targets", library.new_list("str")),
                    entry("where_", library.none("expr")),
                )
            )
        ],
    )

    def query(kind, name, result_count, res_name):
        return library.make_record(
            "query",
            entry("name", name),
            entry("body", library.variant("query_body", kind, library.argument_element(0))),
            entry("res_count", result_count),
            entry("res_name", res_name),
        )

    for kind in ["delete", "insert", "select", "select_body", "update"]:
        library.function(
            "body_" + kind,
            kind,
            "query_body",
            lambda kind=kind: [library.return_value(library.variant("query_body", kind, builder.use("arg")))],
        )
        if kind in ("select_body", "update"):
            continue
        library.function(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [
                library.return_value(
                    query(kind, library.argument_element(1), library.argument_element(2), library.none("str"))
                )
            ],
        )
        library.function(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [
                library.return_value(
                    query(
                        kind,
                        library.argument_element(1),
                        library.argument_element(2),
                        library.some("str", library.argument_element(3)),
                    )
                )
            ],
        )
    # an update returns nothing: its result count is always None
    library.function(
        "update_build_query",
        ("tup", "update", "str"),
        "query",
        lambda: [
            library.return_value(
                query("update", library.argument_element(1), library.variant("res_count", "none"), library.none("str"))
            )
        ],
    )

    # sources, joins, junctions, ctes
    library.function(
        "named_source",
        ("tup", "join_source", ("opt", "str")),
        "named_source",
        lambda: [
            library.return_value(
                library.make_record(
                    "named_source",
                    entry("alias", library.argument_element(1)),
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
    # `(param, types, with_ordinality, columns)`
    library.function(
        "join_source_unnest",
        ("tup", "str", ("list", "type"), "bool", ("list", "str")),
        "join_source",
        lambda: [
            library.return_value(
                library.variant(
                    "join_source",
                    "unnest",
                    library.make_record(
                        "unnest_source",
                        entry("param", library.argument_element(0)),
                        entry("types", library.argument_element(1)),
                        entry("with_ordinality", library.argument_element(2)),
                        entry("columns", library.argument_element(3)),
                    ),
                )
            )
        ],
    )
    library.function(
        "join",
        ("tup", "join_type", "named_source", ("opt", "join_condition")),
        "join",
        lambda: [
            library.return_value(
                library.make_record(
                    "join",
                    entry("condition", library.argument_element(2)),
                    entry("source", library.argument_element(1)),
                    entry("type", library.argument_element(0)),
                )
            )
        ],
    )
    library.function(
        "join_condition_natural",
        "()",
        "join_condition",
        lambda: [library.return_value(library.variant("join_condition", "natural"))],
    )
    library.function(
        "join_condition_on",
        "expr",
        "join_condition",
        lambda: [library.return_value(library.variant("join_condition", "on", builder.use("arg")))],
    )
    library.function(
        "join_condition_using",
        ("list", "str"),
        "join_condition",
        lambda: [library.return_value(library.variant("join_condition", "using", builder.use("arg")))],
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
        "returning",
        ("tup", "expr", ("opt", "str")),
        "returning",
        lambda: [library.return_value(returning(library, library.argument_element(0), library.argument_element(1)))],
    )
    library.function(
        "select_fetch",
        ("tup", ("opt", "expr"), "bool"),
        "select_fetch",
        lambda: [
            library.return_value(
                library.make_record(
                    "select_fetch",
                    entry("quantity", library.argument_element(0)),
                    entry("with_ties", library.argument_element(1)),
                )
            )
        ],
    )


# ---- generate: queries against a version


def declare_generate(library):
    builder, module_builder = library.builder, library.module_builder

    library.function(
        "version_tables_info",
        "version",
        ("map", "str", "table_info"),
        lambda: [
            builder.let("out", library.new_map("str", "table_info")),
            library.each(
                library.accessor(builder.use("arg"), "tables"),
                "table",
                builder.let("field_infos", library.new_list("field_info")),
                library.each(
                    library.accessor(builder.use("table"), "fields"),
                    "field",
                    builder.let("field_type", library.accessor(builder.use("field"), "type")),
                    library.push(
                        builder.use("field_infos"),
                        library.make_record(
                            "field_info",
                            entry("field_id", library.accessor(builder.use("field"), "id")),
                            entry(
                                "has_default",
                                library.or_(
                                    builder.field(builder.use("field_type"), "auto_increment"),
                                    library.is_some(builder.field(builder.use("field_type"), "default")),
                                ),
                            ),
                            entry("sql_name", library.accessor(builder.use("field"), "id")),
                            entry("type", builder.field(builder.use("field_type"), "type")),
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
                            entry("fields", builder.use("field_infos")),
                        ),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    # the SQL split at the markers (`\x01<i>\x01`, `\x01L<i>\x01`, `\x01T<i>\x01`), each marker replaced by its
    # argument (generate's `split(PARAM_MARKER)`)
    library.function(
        "sql_parts",
        ("tup", "str", ("list", "query_arg")),
        ("list", "query_part"),
        lambda: [
            builder.let("parts", library.new_list("query_part")),
            library.cell("current", builder.list_new(module_builder.types_byte())),
            library.cell("odd", library.false()),
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.argument_element(0)),
                "byte",
                library.if_else(
                    library.equal(byte_to_int(builder.use("byte")), library.int_(1)),
                    [
                        library.if_else(
                            library.cell_value("odd"),
                            [
                                builder.let("digits", library.cell_value("current")),
                                builder.let(
                                    "start",
                                    library.if_value(
                                        library.or_(
                                            library.equal(
                                                byte_to_int(library.get(builder.use("digits"), library.int_(0))),
                                                library.int_(ord("L")),
                                            ),
                                            library.equal(
                                                byte_to_int(library.get(builder.use("digits"), library.int_(0))),
                                                library.int_(ord("T")),
                                            ),
                                        ),
                                        library.int_(1),
                                        library.int_(0),
                                    ),
                                ),
                                library.cell("marker_index", library.int_(0)),
                                library.range_(
                                    library.length(builder.use("digits")),
                                    "digit_index",
                                    library.if_(
                                        library.not_(library.less(builder.use("digit_index"), builder.use("start"))),
                                        library.cell_set(
                                            "marker_index",
                                            library.add(
                                                module_builder.operator_mul(
                                                    library.cell_value("marker_index"), library.int_(10)
                                                ),
                                                library.sub(
                                                    byte_to_int(
                                                        library.get(builder.use("digits"), builder.use("digit_index"))
                                                    ),
                                                    library.int_(ord("0")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                library.push(
                                    builder.use("parts"),
                                    library.variant(
                                        "query_part",
                                        "arg",
                                        library.get(library.argument_element(1), library.cell_value("marker_index")),
                                    ),
                                ),
                            ],
                            [
                                library.push(
                                    builder.use("parts"),
                                    library.variant(
                                        "query_part", "text", library.call("utf8", library.cell_value("current"))
                                    ),
                                )
                            ],
                        ),
                        library.cell_set("odd", library.not_(library.cell_value("odd"))),
                        library.cell_set("current", builder.list_new(module_builder.types_byte())),
                    ],
                    [library.push(library.cell_value("current"), builder.use("byte"))],
                ),
            ),
            library.push(
                builder.use("parts"),
                library.variant("query_part", "text", library.call("utf8", library.cell_value("current"))),
            ),
            library.return_value(builder.use("parts")),
        ],
    )

    def build_query():
        query = library.argument_element(1)
        return [
            *query_head(library, query),
            builder.let("context_errors", library.call_method(builder.use("query_context"), "errs")),
            builder.let("returns", library.new_list("column")),
            builder.let(
                "single",
                library.and_(
                    library.equal(library.length(builder.field(builder.use("body_built"), "type")), library.int_(1)),
                    library.not_(library.is_some(builder.field(query, "res_name"))),
                ),
            ),
            counted(
                library,
                "result_index",
                builder.field(builder.use("body_built"), "type"),
                "result_element",
                builder.module_builder.labeled(
                    "result_column",
                    builder.sequence(
                        *column_checks(library, "context_errors"),
                    ),
                ),
            ),
            query_errors(library, "context_errors"),
            library.return_value(
                library.variant(
                    "query_res",
                    "ok",
                    library.make_record(
                        "query_out",
                        entry("name", builder.field(query, "name")),
                        entry(
                            "parts",
                            library.call(
                                "sql_parts",
                                builder.tuple(
                                    builder.field(builder.use("body_built"), "sql"),
                                    library.accessor(builder.use("query_context"), "query_args"),
                                ),
                            ),
                        ),
                        entry("args", library.accessor(builder.use("query_context"), "args")),
                        entry("returns", builder.use("returns")),
                        entry("res_count", builder.field(query, "res_count")),
                        entry("res_name", builder.field(query, "res_name")),
                    ),
                )
            ),
        ]

    library.function("build_query", ("tup", "version", "query"), "query_res", build_query)
    # the statement's text against the version, errors dropped (`build_migration`)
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


def exports(library):
    builder = library.builder

    def function(name):
        return builder.field(builder.use("function_" + name), "func")

    def type_(name):
        return library.type_(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, function(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        entry(
            "version",
            builder.record(
                entry("type", type_("version")),
                entry("new", function("version_new")),
                entry("table", function("version_table")),
                entry("custom_type", function("version_custom_type")),
                entry("build", function("version_build")),
            ),
        ),
        entry(
            "table",
            builder.record(
                entry("type", type_("table")),
                entry("field", function("table_field")),
                entry("index", function("table_index")),
                entry("unique_index", function("table_unique_index")),
                entry("primary_key", function("table_primary_key")),
                entry("foreign_key", function("table_foreign_key")),
                entry("renamed_from", function("table_renamed_from")),
            ),
        ),
        entry(
            "field",
            builder.record(entry("type", type_("field")), entry("renamed_from", function("field_renamed_from"))),
        ),
        entry(
            "index",
            builder.record(entry("type", type_("index")), entry("renamed_from", function("index_renamed_from"))),
        ),
        entry(
            "constraint",
            builder.record(
                entry("type", type_("constraint")),
                entry("renamed_from", function("constraint_renamed_from")),
                entry("on_delete", function("constraint_on_delete")),
                entry("on_update", function("constraint_on_update")),
            ),
        ),
        entry(
            "custom_type",
            builder.record(
                entry("type", type_("custom_type")),
                entry("renamed_from", function("custom_type_renamed_from")),
                entry("field_type", function("custom_type_field_type")),
            ),
        ),
        entry(
            "types",
            builder.record(
                entry("type", type_("type")),
                entry("primitive", type_("type_prim")),
                entry("opt", function("type_opt")),
                entry("simple", function("type_simple_of")),
                entry("simple_type", type_("type_simple")),
                *[entry(name, function("type_" + name)) for name in TYPE_FUNCTIONS],
            ),
        ),
        entry("primitives", builder.record(*[entry(tag, function("primitive_" + tag)) for tag in PRIMITIVES])),
        entry(
            "fields",
            builder.record(
                entry("type", type_("field_type")),
                entry("variant_type", type_("type_variant")),
                entry("opt", function("field_opt")),
                entry("auto_increment", function("field_auto_increment")),
                entry("default", function("field_default")),
                entry("max_len", function("field_max_len")),
                entry("precision", function("field_precision")),
                entry("scale", function("field_scale")),
                *[entry(name, function("field_" + name)) for name in FIELD_FUNCTIONS],
            ),
        ),
        entry(
            "foreign_key_action",
            builder.record(
                entry("type", type_("foreign_key_action")),
                *[entry(tag, function("foreign_key_action_" + tag)) for tag, _, _ in FOREIGN_KEY_ACTIONS],
            ),
        ),
        entry("expr", builder.record(*mariadb_expr.export_pairs(library))),
        entry(
            "res_count",
            builder.record(
                entry("type", type_("res_count")), *[entry(tag, function("res_count_" + tag)) for tag, _ in RES_COUNTS]
            ),
        ),
        entry(
            "select",
            builder.record(
                entry("type", type_("select")),
                entry("new", function("new_select")),
                entry("new_from", function("new_select_from")),
                entry("build_query", function("select_build_query")),
                entry("build_query_named_res", function("select_build_query_named_res")),
                entry("body", function("body_select")),
                entry("fetch", function("select_fetch")),
                entry("fetch_type", type_("select_fetch")),
                entry("lock", group("select_lock", [tag for tag, _ in LOCKS])),
            ),
        ),
        entry(
            "select_body",
            builder.record(
                entry("type", type_("select_body")),
                entry("new", function("new_select_body")),
                entry("new_from", function("new_select_body_from")),
                entry("body", function("body_select_body")),
            ),
        ),
        *[
            entry(
                kind,
                builder.record(
                    entry("type", type_(kind)),
                    entry("new", function("new_" + kind)),
                    entry("build_query", function(kind + "_build_query")),
                    *(
                        []
                        if kind == "update"
                        else [entry("build_query_named_res", function(kind + "_build_query_named_res"))]
                    ),
                    entry("build_migration", function(kind + "_build_migration")),
                    entry("body", function("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
        entry(
            "insert_conflict",
            builder.record(
                entry("type", type_("insert_conflict")), entry("replace", function("insert_conflict_replace"))
            ),
        ),
        entry(
            "insert_source",
            builder.record(
                entry("rows", function("insert_source_rows")), entry("select", function("insert_source_select"))
            ),
        ),
        entry("join_type", group("join_type", JOIN_TYPES)),
        entry(
            "join_condition",
            builder.record(
                entry("type", type_("join_condition")),
                entry("natural", function("join_condition_natural")),
                entry("on", function("join_condition_on")),
                entry("using", function("join_condition_using")),
            ),
        ),
        entry(
            "source",
            builder.record(
                entry("named", function("named_source")),
                entry("empty", function("join_source_empty")),
                entry("table", function("join_source_table")),
                entry("table_id", function("join_source_table_id")),
                entry("subsel", function("join_source_subsel")),
                entry("unnest", function("join_source_unnest")),
                entry("join", function("join")),
                entry("join_type", type_("join")),
                entry("named_type", type_("named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(
                entry("new", function("junction")),
                *[entry(tag, function("junction_op_" + tag)) for tag, _ in JUNCTIONS],
            ),
        ),
        entry("cte", builder.record(entry("type", type_("cte")), entry("new", function("cte_new")))),
        entry("with", function("with_new")),
        entry("returning", function("returning")),
        entry("migrate", function("migrate")),
        entry("build_query", function("build_query")),
        entry("type_debug", function("type_debug")),
        entry("order_type", type_("order")),
        entry("window_spec_type", type_("window_spec")),
        entry(
            "query_res",
            builder.record(
                entry("type", type_("query_res")),
                entry("part_type", type_("query_part")),
                entry("arg_type", type_("query_arg")),
            ),
        ),
        entry("migration_res", builder.record(entry("type", type_("migration_res")))),
    )


def declare_constructors(library):
    """Nullary constructors of the enums the exports name (`primitive_<tag>`, `foreign_key_action_<tag>`)."""
    for tag in PRIMITIVES:
        library.function(
            "primitive_" + tag,
            "()",
            "type_prim",
            lambda tag=tag: [library.return_value(library.variant("type_prim", tag))],
        )
    for tag, _, _ in FOREIGN_KEY_ACTIONS:
        library.function(
            "foreign_key_action_" + tag,
            "()",
            "foreign_key_action",
            lambda tag=tag: [library.return_value(library.variant("foreign_key_action", tag))],
        )
