"""good_ormning_pg.atz, query part: the statements of `pg/query/{select,select_body,insert,update,delete,utils}.rs`,
their builders (`pg/mod.rs`) and `build_query`, the query half of the crate's `generate`: a query built against a
version yields its SQL text with `$N` parameters, the parameters (name and type, in placeholder order) and the result
columns. Also the field migration default (`pg/graph/field.rs` create)."""

from ..source_builder import entry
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
    exports_operators,
    exports_results,
    exports_schema,
    exports_select_body,
    exports_tail,
    exports_version,
    extra_sql_list,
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
RESULT_COUNTS = [("many", "Many"), ("maybe_one", "MaybeOne"), ("none", "None"), ("one", "One")]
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
    library.enum("res_count", [tag for tag, _ in RESULT_COUNTS])
    library.record("returning", [("e", "expr"), ("rename", ("opt", "str"))])
    library.enum("join_type", JOIN_TYPES)
    library.record(
        "function_source",
        [("name", "str"), ("args", ("list", "expr")), ("with_ordinality", "bool"), ("columns", ("list", "str"))],
    )
    library.union(
        "join_source",
        [("empty", None), ("func", "function_source"), ("lateral", "select"), ("subsel", "select"), ("table", "str")],
    )
    library.record("named_source", [("alias", ("opt", "str")), ("source", "join_source")])
    library.record("join", [("on", ("opt", "expr")), ("source", "named_source"), ("type", "join_type")])
    library.enum("junction_op", [tag for tag, _ in JUNCTIONS])
    library.record("junction", [("body", "query_body"), ("op", "junction_op")])
    library.record("cte_column", [("field_id", "str"), ("sql_name", "str"), ("type", ("opt", "type"))])
    library.object("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
    library.record("with", [("ctes", ("list", "cte")), ("recursive", "bool")])
    library.union("query_body", [(kind, kind) for kind in QUERY_KINDS])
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
    library.enum("lock_strength", [tag for tag, _ in LOCK_STRENGTHS])
    library.enum("lock_wait", LOCK_WAITS)
    library.record("select_lock", [("strength", "lock_strength"), ("of", ("list", "str")), ("wait", "lock_wait")])
    library.object(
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
    for name, tags in [
        ("join_type", JOIN_TYPES),
        ("junction_op", [tag for tag, _ in JUNCTIONS]),
        ("lock_strength", [tag for tag, _ in LOCK_STRENGTHS]),
        ("lock_wait", LOCK_WAITS),
    ]:
        for tag in tags:
            library.function(
                name + "_" + tag,
                "()",
                name,
                lambda name=name, tag=tag: [library.return_value(library.variant(name, tag))],
            )
    library.function(
        "insert_conflict_do_nothing",
        "()",
        "insert_conflict",
        lambda: [library.return_value(library.variant("insert_conflict", "do_nothing"))],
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

    def join_optional_type(type_):
        """The crate's outer-join nullability (`select.rs` Left/Full): a non-optional type becomes optional and
        non-array, an optional one is kept."""
        return library.if_value(
            builder.field(type_, "type", "opt"),
            type_,
            library.make_record(
                "binding_type",
                entry("binding", builder.field(type_, "binding")),
                entry(
                    "type",
                    library.make_record(
                        "type",
                        entry("arr", library.false()),
                        entry("opt", library.true()),
                        entry("type", builder.field(type_, "type", "type")),
                    ),
                ),
            ),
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
        return library.match(operator, "_", [(tag, library.string(sql)) for tag, sql in JUNCTIONS])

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
                library.cell("column_index", library.int_(0)),
                library.each(
                    builder.use("columns"),
                    "column",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("column_index")),
                        tokens_push(builder.use("out"), ","),
                    ),
                    library.cell_set("column_index", library.add(library.cell_value("column_index"), library.int_(1))),
                    tokens_push_identifier(builder.use("out"), builder.field(builder.use("column"), "sql_name")),
                ),
                tokens_push(builder.use("out"), ")"),
                tokens_push(builder.use("out"), "as"),
                tokens_push(builder.use("out"), "("),
                library.if_(
                    builder.field(with_clause, "recursive"),
                    builder.let("real_errors", library.accessor(context, "errs")),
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
                        "position",
                        builder.let("column", library.get(builder.use("columns"), builder.use("position"))),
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
                                        builder.use("position"),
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
                                                        builder.use("position"),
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
                    "cte_body_built",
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
                            library.length(builder.field(builder.use("cte_body_built"), "type")),
                            library.length(builder.use("columns")),
                        )
                    ),
                    context_error(
                        library,
                        context,
                        builder.use("cte_path"),
                        "Select returns ",
                        library.to_string(library.length(builder.field(builder.use("cte_body_built"), "type"))),
                        " columns but the CTE needs exactly ",
                        library.to_string(library.length(builder.use("columns"))),
                        " columns",
                    ),
                ),
                builder.let("fields", library.new_list("field_info")),
                library.range_(
                    library.length(builder.use("columns")),
                    "position",
                    builder.let("column", library.get(builder.use("columns"), builder.use("position"))),
                    builder.let(
                        "has_returned",
                        library.less(
                            builder.use("position"),
                            library.length(builder.field(builder.use("cte_body_built"), "type")),
                        ),
                    ),
                    builder.let(
                        "constraint_type",
                        library.match(
                            builder.field(builder.use("column"), "type"),
                            "wanted_type",
                            [
                                (
                                    "some",
                                    library.block_value(
                                        library.if_(
                                            builder.use("has_returned"),
                                            library.call(
                                                "check_assignable",
                                                builder.tuple(
                                                    library.accessor(context, "errs"),
                                                    path_push(
                                                        builder.use("cte_path"),
                                                        "Select return ",
                                                        library.to_string(builder.use("position")),
                                                    ),
                                                    builder.use("wanted_type"),
                                                    library.one_binding_type(
                                                        builder.field(
                                                            library.get(
                                                                builder.field(builder.use("cte_body_built"), "type"),
                                                                builder.use("position"),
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
                                        builder.use("has_returned"),
                                        library.some(
                                            "type",
                                            builder.field(
                                                library.get(
                                                    builder.field(builder.use("cte_body_built"), "type"),
                                                    builder.use("position"),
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
                        builder.use("constraint_type"),
                        "column_type",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            library.push(
                                builder.use("fields"),
                                library.make_record(
                                    "field_info",
                                    entry("field_id", builder.field(builder.use("column"), "field_id")),
                                    entry("sql_name", builder.field(builder.use("column"), "sql_name")),
                                    entry("type", builder.use("column_type")),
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
                tokens_push(builder.use("out"), builder.field(builder.use("cte_body_built"), "sql")),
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
                builder.let(
                    "junction_path",
                    path_push(path, "Junction ", library.to_string(library.cell_value("junction_index"))),
                ),
                library.cell_set("junction_index", library.add(library.cell_value("junction_index"), library.int_(1))),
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
                library.drop(
                    library.call(
                        "check_general_same",
                        builder.tuple(
                            context,
                            builder.use("junction_path"),
                            base,
                            builder.field(builder.use("junction_built"), "type"),
                        ),
                    )
                ),
                tokens_push(builder.use("out"), builder.field(builder.use("junction_built"), "sql")),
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
                    ("left", library.each(new_fields, "new_field", put(join_optional_type(builder.use("new_field"))))),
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
                            library.each(new_fields, "new_field", put(join_optional_type(builder.use("new_field")))),
                        ),
                    ),
                ],
            )
        ]

    library.function("join_scope_add", ("tup", "scope", "join_type", ("list", "binding_type")), None, join_scope_add)

    def join_sql(join_type):
        return library.match(join_type, "_", [(join_type, library.string(sql)) for join_type, sql in JOIN_SQL.items()])

    # The output columns of a table function source (`select.rs` `JoinSource::Func`, the `'fields` block):
    # `((ctx, path, func, alias, arg types))`.
    def function_source_fields():
        context, path, function_source, alias, argument_types = [library.argument_element(i) for i in range(5)]
        name = builder.field(function_source, "name")

        def argument_path(i):
            return path_push(path, "Arg ", library.to_string(i))

        def scalar(i, then):
            """`assert_scalar` of argument `i`'s type, `then(type_)` the statements on success; returns no columns on
            failure."""
            return builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(library.accessor(context, "errs"), argument_path(i), library.get(argument_types, i)),
                ),
                "scalar_type",
                None,
                ("none", library.return_value(library.new_list("binding_type"))),
                ("some", builder.sequence(*then(builder.use("scalar_type")))),
            )

        return [
            builder.let("types", library.new_list("type")),
            library.if_else(
                library.equal(name, library.string("unnest")),
                [
                    library.range_(
                        library.length(argument_types),
                        "argument_index",
                        scalar(
                            builder.use("argument_index"),
                            lambda type_: [
                                library.if_(
                                    library.not_(builder.field(type_, "arr")),
                                    context_error(
                                        library,
                                        context,
                                        argument_path(builder.use("argument_index")),
                                        "`unnest` arguments must be arrays, but got ",
                                        library.call("type_debug", type_),
                                    ),
                                    library.return_value(library.new_list("binding_type")),
                                ),
                                library.push(builder.use("types"), library.with_flag(type_, "arr", library.false())),
                            ],
                        ),
                    )
                ],
                [
                    library.if_else(
                        library.equal(name, library.string("generate_series")),
                        [
                            library.if_(
                                library.equal(library.length(argument_types), library.int_(0)),
                                context_error(library, context, path, "`generate_series` needs a start argument"),
                                library.return_value(library.new_list("binding_type")),
                            ),
                            scalar(
                                library.int_(0),
                                lambda type_: [
                                    library.push(
                                        builder.use("types"),
                                        library.make_record(
                                            "type",
                                            entry("arr", library.false()),
                                            entry("opt", library.false()),
                                            entry("type", builder.field(type_, "type")),
                                        ),
                                    )
                                ],
                            ),
                        ],
                        [
                            context_error(
                                library,
                                context,
                                path,
                                "Unsupported table function ",
                                name,
                                ", its output columns aren't known (supported: unnest, generate_series)",
                            ),
                            library.return_value(library.new_list("binding_type")),
                        ],
                    )
                ],
            ),
            builder.let("names", library.new_list("str")),
            library.if_else(
                library.equal(library.length(builder.use("types")), library.int_(1)),
                [
                    library.push(
                        builder.use("names"),
                        library.match(alias, "alias_name", [("some", builder.use("alias_name")), ("none", name)]),
                    )
                ],
                [
                    library.range_(
                        library.length(builder.use("types")), "name_index", library.push(builder.use("names"), name)
                    )
                ],
            ),
            library.if_(
                builder.field(function_source, "with_ordinality"),
                library.push(builder.use("types"), library.make_type("i64")),
                library.push(builder.use("names"), library.string("ordinality")),
            ),
            builder.let("column_aliases", builder.field(function_source, "columns")),
            library.if_(
                library.less(library.int_(0), library.length(builder.use("column_aliases"))),
                library.if_(
                    library.not_(library.is_some(alias)),
                    context_error(library, context, path, "Column aliases on a table function need a table alias"),
                ),
                library.if_(
                    library.less(library.length(builder.use("names")), library.length(builder.use("column_aliases"))),
                    context_error(
                        library,
                        context,
                        path,
                        "Table function ",
                        name,
                        " has ",
                        library.to_string(library.length(builder.use("names"))),
                        " columns but ",
                        library.to_string(library.length(builder.use("column_aliases"))),
                        " aliases were given",
                    ),
                ),
                library.range_(
                    library.length(builder.use("column_aliases")),
                    "alias_index",
                    library.if_(
                        library.less(builder.use("alias_index"), library.length(builder.use("names"))),
                        library.list_set(
                            builder.use("names"),
                            builder.use("alias_index"),
                            library.get(builder.use("column_aliases"), builder.use("alias_index")),
                        ),
                    ),
                ),
            ),
            builder.let("seen", library.new_list("str")),
            library.each(
                builder.use("names"),
                "name",
                library.if_else(
                    contains(library, builder.use("seen"), lambda value: value, builder.use("name")),
                    [
                        context_error(
                            library,
                            context,
                            path,
                            "Table function ",
                            name,
                            " has multiple columns named ",
                            library.call("string_debug", builder.use("name")),
                            ", give them column aliases",
                        )
                    ],
                    [library.push(builder.use("seen"), builder.use("name"))],
                ),
            ),
            builder.let("out", library.new_list("binding_type")),
            library.range_(
                library.length(builder.use("names")),
                "column_index",
                library.push(
                    builder.use("out"),
                    library.make_record(
                        "binding_type",
                        entry(
                            "binding",
                            library.make_record(
                                "binding",
                                entry("id", library.get(builder.use("names"), builder.use("column_index"))),
                                entry("table_id", name),
                            ),
                        ),
                        entry("type", library.get(builder.use("types"), builder.use("column_index"))),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ]

    library.function(
        "function_source_fields",
        (
            "tup",
            "query_context",
            ("list", "str"),
            "function_source",
            ("opt", "str"),
            ("list", ("list", "binding_type")),
        ),
        ("list", "binding_type"),
        function_source_fields,
    )

    def named_source_build():
        context, path, source = library.argument_element(0), library.argument_element(1), library.argument_element(2)

        def subselect(lateral):
            return library.block_value(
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
                *([tokens_push(builder.use("out"), "lateral")] if lateral else []),
                tokens_push(builder.use("out"), "("),
                tokens_push(builder.use("out"), builder.field(builder.use("subselect_built"), "sql")),
                tokens_push(builder.use("out"), ")"),
                builder.field(builder.use("subselect_built"), "type"),
            )

        return [
            builder.let("out", new_tokens()),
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
                        ("subsel", subselect(False)),
                        ("lateral", subselect(True)),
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
                                table_fields(library, builder.use("info")),
                            ),
                        ),
                        (
                            "func",
                            library.block_value(
                                tokens_push_identifier(
                                    builder.use("out"), builder.field(builder.use("join_source"), "name")
                                ),
                                tokens_push(builder.use("out"), "("),
                                builder.let("argument_types", library.new_list(("list", "binding_type"))),
                                library.cell("argument_index", library.int_(0)),
                                library.each(
                                    builder.field(builder.use("join_source"), "args"),
                                    "argument",
                                    library.if_(
                                        library.less(library.int_(0), library.cell_value("argument_index")),
                                        tokens_push(builder.use("out"), ","),
                                    ),
                                    builder.let(
                                        "argument_built",
                                        library.build(
                                            context,
                                            path_push(
                                                path, "Arg ", library.to_string(library.cell_value("argument_index"))
                                            ),
                                            library.call("scope_new"),
                                            builder.use("argument"),
                                        ),
                                    ),
                                    library.cell_set(
                                        "argument_index",
                                        library.add(library.cell_value("argument_index"), library.int_(1)),
                                    ),
                                    library.push(
                                        builder.use("argument_types"),
                                        builder.field(builder.use("argument_built"), "type"),
                                    ),
                                    tokens_push(
                                        builder.use("out"), builder.field(builder.use("argument_built"), "sql")
                                    ),
                                ),
                                tokens_push(builder.use("out"), ")"),
                                library.if_(
                                    builder.field(builder.use("join_source"), "with_ordinality"),
                                    tokens_push(builder.use("out"), "with ordinality"),
                                ),
                                library.call(
                                    "function_source_fields",
                                    builder.tuple(
                                        context,
                                        path,
                                        builder.use("join_source"),
                                        builder.field(source, "alias"),
                                        builder.use("argument_types"),
                                    ),
                                ),
                            ),
                        ),
                        ("empty", library.new_list("binding_type")),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(source, "alias"),
                "alias",
                None,
                ("none", library.return_value(built(builder.use("fields"), text(builder.use("out"))))),
                (
                    "some",
                    builder.sequence(
                        tokens_push(builder.use("out"), "as"),
                        tokens_push_identifier(builder.use("out"), builder.use("alias")),
                        builder.match_of(
                            builder.field(source, "source"),
                            "aliased_join_source",
                            builder.sequence(),
                            (
                                "func",
                                library.if_(
                                    library.less(
                                        library.int_(0),
                                        library.length(builder.field(builder.use("aliased_join_source"), "columns")),
                                    ),
                                    tokens_push(builder.use("out"), "("),
                                    library.cell("column_alias_index", library.int_(0)),
                                    library.each(
                                        builder.field(builder.use("aliased_join_source"), "columns"),
                                        "column_alias",
                                        library.if_(
                                            library.less(library.int_(0), library.cell_value("column_alias_index")),
                                            tokens_push(builder.use("out"), ","),
                                        ),
                                        library.cell_set(
                                            "column_alias_index",
                                            library.add(library.cell_value("column_alias_index"), library.int_(1)),
                                        ),
                                        tokens_push_identifier(builder.use("out"), builder.use("column_alias")),
                                    ),
                                    tokens_push(builder.use("out"), ")"),
                                ),
                            ),
                            (
                                "table",
                                builder.call_method(
                                    library.accessor(context, "table_aliases"),
                                    "put",
                                    builder.tuple(builder.use("alias"), builder.use("aliased_join_source")),
                                ),
                            ),
                        ),
                        builder.let("aliased", library.new_list("binding_type")),
                        library.each(
                            builder.use("fields"),
                            "field",
                            library.push(
                                builder.use("aliased"),
                                library.make_record(
                                    "binding_type",
                                    entry(
                                        "binding",
                                        library.make_record(
                                            "binding",
                                            entry("id", builder.field(builder.use("field"), "binding", "id")),
                                            entry("table_id", builder.use("alias")),
                                        ),
                                    ),
                                    entry("type", builder.field(builder.use("field"), "type")),
                                ),
                            ),
                        ),
                        library.return_value(built(builder.use("aliased"), text(builder.use("out")))),
                    ),
                ),
            ),
        ]

    library.function(
        "named_source_build", ("tup", "query_context", ("list", "str"), "named_source"), "built", named_source_build
    )

    def checked_boolean_clause(out, context, path, clause, segment, expr, scope):
        return query_common.checked_boolean_clause(
            library, ("clause_expr", "clause_path", "clause_built"), out, context, path, clause, segment, expr, scope
        )

    def where_clause(out, context, path, where, scope):
        return checked_boolean_clause(out, context, path, "where", "Where", where, scope)

    def group_clause(out, context, path, group, scope):
        return library.if_(
            library.less(library.int_(0), library.length(group)),
            tokens_push(out, "group by"),
            library.cell("group_index", library.int_(0)),
            library.each(
                group,
                "group_expr",
                builder.let(
                    "group_path",
                    path_push(path, "Group by clause ", library.to_string(library.cell_value("group_index"))),
                ),
                library.if_(library.less(library.int_(0), library.cell_value("group_index")), tokens_push(out, ",")),
                library.cell_set("group_index", library.add(library.cell_value("group_index"), library.int_(1))),
                builder.let(
                    "group_built", library.build(context, builder.use("group_path"), scope, builder.use("group_expr"))
                ),
                tokens_push(out, builder.field(builder.use("group_built"), "sql")),
            ),
        )

    def source_and_joins(context, path, source, joins, lateral):
        """Builds the source and the joins into `from_built`, `scope` and `join_sqls`; `lateral` pushes the scope so
        far as an outer scope while building a lateral or function join source (select only)."""
        return [
            builder.let("from_built", library.call("named_source_build", builder.tuple(context, path, source))),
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
                joins,
                "join",
                builder.let("join_path", path_push(path, "Join ", library.to_string(library.cell_value("join_index")))),
                library.cell_set("join_index", library.add(library.cell_value("join_index"), library.int_(1))),
                builder.let("join_tokens", new_tokens()),
                tokens_push(builder.use("join_tokens"), join_sql(builder.field(builder.use("join"), "type"))),
                tokens_push(builder.use("join_tokens"), "join"),
                *(
                    [
                        builder.let(
                            "lateral",
                            library.is_tag(builder.field(builder.use("join"), "source", "source"), ["lateral", "func"]),
                        ),
                        library.if_(
                            builder.use("lateral"),
                            library.call_method(
                                context, "push_outer", library.call("scope_clone", builder.use("scope"))
                            ),
                        ),
                    ]
                    if lateral
                    else []
                ),
                builder.let(
                    "join_built",
                    library.call(
                        "named_source_build",
                        builder.tuple(context, builder.use("join_path"), builder.field(builder.use("join"), "source")),
                    ),
                ),
                *(
                    [library.if_(builder.use("lateral"), library.call_method(context, "pop_outer", builder.tuple()))]
                    if lateral
                    else []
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
                            *(
                                [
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
                                            context,
                                            builder.use("join_path"),
                                            builder.field(builder.use("on_built"), "type"),
                                        ),
                                    ),
                                ]
                                if lateral
                                else [
                                    builder.let(
                                        "on_built",
                                        library.build(
                                            context, builder.use("join_path"), builder.use("scope"), builder.use("on")
                                        ),
                                    )
                                ]
                            ),
                            tokens_push(builder.use("join_tokens"), builder.field(builder.use("on_built"), "sql")),
                        ),
                    ),
                ),
                library.push(builder.use("join_sqls"), text(builder.use("join_tokens"))),
            ),
        ]

    # `check_count_type((ctx, path, clause, type))` (select.rs)
    library.function(
        "check_count_type",
        ("tup", "query_context", ("list", "str"), "str", ("list", "binding_type")),
        None,
        lambda: [
            builder.match_of(
                library.call(
                    "assert_scalar",
                    builder.tuple(
                        library.accessor(library.argument_element(0), "errs"),
                        library.argument_element(1),
                        library.argument_element(3),
                    ),
                ),
                "scalar_type",
                builder.sequence(),
                (
                    "some",
                    library.if_(
                        library.or_(
                            library.not_(
                                library.is_tag(
                                    builder.field(builder.use("scalar_type"), "type", "type"),
                                    ["any_int", "i16", "i32", "i64", "u32"],
                                )
                            ),
                            builder.field(builder.use("scalar_type"), "opt"),
                        ),
                        context_error(
                            library,
                            library.argument_element(0),
                            library.argument_element(1),
                            library.argument_element(2),
                            " must be a non-optional integer, but the expression has type ",
                            library.call("type_debug", builder.use("scalar_type")),
                        ),
                    ),
                ),
            )
        ],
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
            builder.let("scope", library.call("scope_new")),
            *source_and_joins(context, path, query_get("table"), query_get("join"), True),
            tokens_push(builder.use("out"), "select"),
            library.if_(query_get("distinct"), tokens_push(builder.use("out"), "distinct")),
            library.if_(
                library.less(library.int_(0), library.length(query_get("distinct_on"))),
                tokens_push(builder.use("out"), "distinct on ("),
                library.cell("distinct_index", library.int_(0)),
                library.each(
                    query_get("distinct_on"),
                    "distinct_expr",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("distinct_index")),
                        tokens_push(builder.use("out"), ","),
                    ),
                    builder.let(
                        "distinct_built",
                        library.build(
                            context,
                            path_push(path, "Distinct on ", library.to_string(library.cell_value("distinct_index"))),
                            builder.use("scope"),
                            builder.use("distinct_expr"),
                        ),
                    ),
                    library.cell_set(
                        "distinct_index", library.add(library.cell_value("distinct_index"), library.int_(1))
                    ),
                    tokens_push(builder.use("out"), builder.field(builder.use("distinct_built"), "sql")),
                ),
                tokens_push(builder.use("out"), ")"),
            ),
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
            library.if_(
                library.not_(library.is_tag(builder.field(query_get("table"), "source"), ["empty"])),
                tokens_push(builder.use("out"), "from"),
                tokens_push(builder.use("out"), builder.field(builder.use("from_built"), "sql")),
                library.each(
                    builder.use("join_sqls"), "join_sql", tokens_push(builder.use("out"), builder.use("join_sql"))
                ),
            ),
            where_clause(builder.use("out"), context, path, query_get("where_"), builder.use("scope")),
            group_clause(builder.use("out"), context, path, query_get("group"), builder.use("scope")),
            checked_boolean_clause(
                builder.use("out"), context, path, "having", "Having", query_get("having"), builder.use("scope")
            ),
            library.if_(
                library.less(library.int_(0), library.length(query_get("junctions"))),
                tokens_push(
                    builder.use("out"),
                    library.call(
                        "junction_build", builder.tuple(context, path, builder.use("out_type"), query_get("junctions"))
                    ),
                ),
            ),
            builder.let("order_scope", library.call("scope_clone", builder.use("scope"))),
            library.each(
                builder.use("out_type"),
                "output_type",
                library.if_(
                    library.not_(
                        library.equal(builder.field(builder.use("output_type"), "binding", "id"), library.string(""))
                    ),
                    library.call(
                        "scope_put",
                        builder.tuple(
                            builder.use("order_scope"),
                            library.make_record(
                                "binding",
                                entry("id", builder.field(builder.use("output_type"), "binding", "id")),
                                entry("table_id", library.string("")),
                            ),
                            builder.field(builder.use("output_type"), "type"),
                        ),
                    ),
                ),
            ),
            order_clause(
                library,
                builder.use("out"),
                context,
                path,
                query_get("order"),
                builder.use("order_scope"),
                "Order by clause ",
            ),
            *[
                builder.match_of(
                    query_get(clause),
                    "count_expr",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("out"), clause),
                            builder.let("count_path", path_push(path, clause)),
                            builder.let(
                                "count_built",
                                library.build(
                                    context, builder.use("count_path"), builder.use("scope"), builder.use("count_expr")
                                ),
                            ),
                            library.call(
                                "check_count_type",
                                builder.tuple(
                                    context,
                                    builder.use("count_path"),
                                    library.string(clause),
                                    builder.field(builder.use("count_built"), "type"),
                                ),
                            ),
                            tokens_push(builder.use("out"), builder.field(builder.use("count_built"), "sql")),
                        ),
                    ),
                )
                for clause in ["limit", "offset"]
            ],
            builder.match_of(
                query_get("fetch"),
                "fetch",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        library.if_(
                            library.is_some(query_get("limit")),
                            context_error(library, context, path, "A select can't have both `limit` and `fetch`"),
                        ),
                        library.if_(
                            library.and_(
                                builder.field(builder.use("fetch"), "with_ties"),
                                library.equal(library.length(query_get("order")), library.int_(0)),
                            ),
                            context_error(library, context, path, "`fetch ... with ties` requires `order by`"),
                        ),
                        tokens_push(builder.use("out"), "fetch first"),
                        builder.match_of(
                            builder.field(builder.use("fetch"), "quantity"),
                            "quantity",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(
                                    builder.let("fetch_path", path_push(path, "Fetch")),
                                    builder.let(
                                        "fetch_built",
                                        library.build(
                                            context,
                                            builder.use("fetch_path"),
                                            builder.use("scope"),
                                            builder.use("quantity"),
                                        ),
                                    ),
                                    library.call(
                                        "check_count_type",
                                        builder.tuple(
                                            context,
                                            builder.use("fetch_path"),
                                            library.string("fetch"),
                                            builder.field(builder.use("fetch_built"), "type"),
                                        ),
                                    ),
                                    tokens_push(builder.use("out"), builder.field(builder.use("fetch_built"), "sql")),
                                ),
                            ),
                        ),
                        tokens_push(
                            builder.use("out"),
                            library.if_value(
                                builder.field(builder.use("fetch"), "with_ties"),
                                library.string("rows with ties"),
                                library.string("rows only"),
                            ),
                        ),
                    ),
                ),
            ),
            library.if_(
                library.and_(
                    library.less(library.int_(0), library.length(query_get("lock"))),
                    library.or_(
                        query_get("distinct"),
                        library.less(library.int_(0), library.length(query_get("distinct_on"))),
                        library.less(library.int_(0), library.length(query_get("group"))),
                        library.is_some(query_get("having")),
                        library.less(library.int_(0), library.length(query_get("junctions"))),
                    ),
                ),
                context_error(
                    library,
                    context,
                    path,
                    "Row locks can't be used with `distinct`, `group by`, `having`, or set operations",
                ),
            ),
            builder.let("lock_sources", library.new_list("named_source", query_get("table"))),
            library.each(
                query_get("join"),
                "join",
                library.push(builder.use("lock_sources"), builder.field(builder.use("join"), "source")),
            ),
            library.cell("lock_index", library.int_(0)),
            library.each(
                query_get("lock"),
                "lock",
                builder.let("lock_path", path_push(path, "Lock ", library.to_string(library.cell_value("lock_index")))),
                library.cell_set("lock_index", library.add(library.cell_value("lock_index"), library.int_(1))),
                tokens_push(
                    builder.use("out"),
                    library.match(
                        builder.field(builder.use("lock"), "strength"),
                        "_",
                        [(tag, library.string(sql)) for tag, sql in LOCK_STRENGTHS],
                    ),
                ),
                library.if_(
                    library.less(library.int_(0), library.length(builder.field(builder.use("lock"), "of"))),
                    tokens_push(builder.use("out"), "of"),
                    library.cell("of_index", library.int_(0)),
                    library.each(
                        builder.field(builder.use("lock"), "of"),
                        "of_name",
                        library.if_(
                            library.less(library.int_(0), library.cell_value("of_index")),
                            tokens_push(builder.use("out"), ","),
                        ),
                        library.cell_set("of_index", library.add(library.cell_value("of_index"), library.int_(1))),
                        builder.match_of(
                            library.call(
                                "lock_source_sql_name",
                                builder.tuple(context, builder.use("lock_sources"), builder.use("of_name")),
                            ),
                            "lock_sql_name",
                            None,
                            ("some", tokens_push_identifier(builder.use("out"), builder.use("lock_sql_name"))),
                            (
                                "none",
                                context_error(
                                    library,
                                    context,
                                    builder.use("lock_path"),
                                    "Locked table ",
                                    library.call("string_debug", builder.use("of_name")),
                                    " isn't a source in this select",
                                ),
                            ),
                        ),
                    ),
                ),
                library.match(
                    builder.field(builder.use("lock"), "wait"),
                    "_",
                    [
                        ("nowait", tokens_push(builder.use("out"), "nowait")),
                        ("skip_locked", tokens_push(builder.use("out"), "skip locked")),
                    ],
                    builder.sequence(),
                ),
            ),
            library.return_value(built(builder.use("out_type"), text(builder.use("out")))),
        ]

    # The SQL name a `for ... of NAME` lock refers to: the first source aliased NAME (its alias), or the first
    # unaliased table source with id NAME (its SQL name, if the table is known).
    library.function(
        "lock_source_sql_name",
        ("tup", "query_context", ("list", "named_source"), "str"),
        ("opt", "str"),
        lambda: [
            library.each(
                library.argument_element(1),
                "lock_source",
                builder.match_of(
                    builder.field(builder.use("lock_source"), "alias"),
                    "alias",
                    None,
                    (
                        "some",
                        library.if_(
                            library.equal(builder.use("alias"), library.argument_element(2)),
                            library.return_value(library.some("str", builder.use("alias"))),
                        ),
                    ),
                    (
                        "none",
                        builder.match_of(
                            builder.field(builder.use("lock_source"), "source"),
                            "table_id",
                            builder.sequence(),
                            (
                                "table",
                                library.if_(
                                    library.equal(builder.use("table_id"), library.argument_element(2)),
                                    library.return_value(
                                        library.if_value(
                                            has_table(library, library.argument_element(0), builder.use("table_id")),
                                            library.some(
                                                "str",
                                                library.accessor(
                                                    lookup_table(
                                                        library, library.argument_element(0), builder.use("table_id")
                                                    ),
                                                    "sql_name",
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
            library.return_value(library.none("str")),
        ],
    )

    library.function(
        "select_build", ("tup", "select", "query_context", ("list", "str"), "res_count"), "built", select_build
    )

    # ---- select_body.rs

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
            builder.let("scope", library.call("scope_clone", inject)),
            *source_and_joins(context, path, query_get("table"), query_get("join"), False),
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
            where_clause(builder.use("out"), context, path, query_get("where_"), builder.use("scope")),
            group_clause(builder.use("out"), context, path, query_get("group"), builder.use("scope")),
            checked_boolean_clause(
                builder.use("out"), context, path, "having", "Having", query_get("having"), builder.use("scope")
            ),
            order_clause(
                library, builder.use("out"), context, path, query_get("order"), builder.use("scope"), "Order by clause "
            ),
            *[
                builder.match_of(
                    query_get(clause),
                    "count_expr",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("out"), clause),
                            builder.let("count_path", path_push(path, label)),
                            builder.let(
                                "count_built",
                                library.build(
                                    context, builder.use("count_path"), builder.use("scope"), builder.use("count_expr")
                                ),
                            ),
                            library.drop(
                                library.call(
                                    "check_general_same",
                                    builder.tuple(
                                        context,
                                        builder.use("count_path"),
                                        builder.field(builder.use("count_built"), "type"),
                                        library.one_binding_type(library.make_type("i64")),
                                    ),
                                )
                            ),
                            tokens_push(builder.use("out"), builder.field(builder.use("count_built"), "sql")),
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

    def insert_intro(query_get):
        return [tokens_push(builder.use("out"), "insert into")]

    def insert_conflict(context, path, query_get, info, table_field):
        """`on conflict (...)`, the target required for `do update`."""
        return [
            builder.let(
                "conflict_fields",
                library.match(
                    builder.use("on_conflict"),
                    "action",
                    [
                        ("do_nothing", library.new_list("field_ref")),
                        ("do_nothing_on", builder.use("action")),
                        ("do_update", builder.field(builder.use("action"), "conflict")),
                    ],
                ),
            ),
            builder.let(
                "set",
                library.match(
                    builder.use("on_conflict"),
                    "action",
                    [("do_update", library.some(("list", "set_pair"), builder.field(builder.use("action"), "set")))],
                    library.none(("list", "set_pair")),
                ),
            ),
            *conflict_target(library, context, path, query_get, table_field),
            builder.match_of(
                builder.use("set"),
                "set_pairs",
                None,
                (
                    "some",
                    builder.sequence(
                        library.if_(
                            library.equal(library.length(builder.use("conflict_fields")), library.int_(0)),
                            context_error(
                                library,
                                context,
                                path,
                                "PostgreSQL requires a conflict target (list of fields) for `on conflict do update`",
                            ),
                        ),
                        *conflict_update(library, context, path, query_get, info),
                    ),
                ),
                ("none", tokens_push(builder.use("out"), "do nothing")),
            ),
        ]

    library.function(
        "insert_build",
        ("tup", "insert", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: insert_build(library, insert_intro, insert_conflict),
    )

    # ---- update.rs, delete.rs

    library.function(
        "update_build",
        ("tup", "update", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: update_build(library, lambda query: [], where_clause),
    )

    library.function(
        "delete_build",
        ("tup", "delete", "query_context", ("list", "str"), "res_count"),
        "built",
        lambda: delete_build(
            library,
            lambda query: [],
            lambda context, path: extra_sql_list(library, "using", "using_index"),
            where_clause,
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
        pusher(library, object_name, "join", "join", "join")
        pusher(library, object_name, "junction", "junctions", "junction")
        setter(library, object_name, "having", "having", "expr", lambda value: library.some("expr", value))
    setter(library, "select", "with", "with", "with", lambda value: library.some("with", value))
    setter(library, "select", "distinct_on", "distinct_on", ("list", "expr"))
    setter(library, "select", "fetch", "fetch", "select_fetch", lambda value: library.some("select_fetch", value))
    pusher(library, "select", "lock", "lock", "select_lock")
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
    pusher(library, "update", "from", "from", "named_source")
    pusher(library, "delete", "using", "using", "named_source")
    setter(library, "delete", "with", "with", "with", lambda value: library.some("with", value))

    def table_source(table):
        """`pg/mod.rs` `new_select`/`new_select_body`: the table aliased by its own id."""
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
                    entry("returning", library.new_list("returning")),
                    entry("table", library.accessor(builder.use("arg"), "id")),
                    entry("where_", library.none("expr")),
                    entry("with", library.none("with")),
                )
            )
        ],
    )
    for kind in QUERY_KINDS:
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
    for kind in ["subsel", "lateral"]:
        library.function(
            "join_source_" + kind,
            "select",
            "join_source",
            lambda kind=kind: [library.return_value(library.variant("join_source", kind, builder.use("arg")))],
        )
    library.function(
        "join_source_func",
        ("tup", "str", ("list", "expr"), "bool", ("list", "str")),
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
                        entry("with_ordinality", library.argument_element(2)),
                        entry("columns", library.argument_element(3)),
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
    library.function(
        "select_lock",
        ("tup", "lock_strength", ("list", "str"), "lock_wait"),
        "select_lock",
        lambda: [
            library.return_value(
                library.make_record(
                    "select_lock",
                    entry("strength", library.argument_element(0)),
                    entry("of", library.argument_element(1)),
                    entry("wait", library.argument_element(2)),
                )
            )
        ],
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
                builder.let("field_infos", library.new_list("field_info")),
                library.each(
                    library.accessor(builder.use("table"), "fields"),
                    "field",
                    library.push(
                        builder.use("field_infos"),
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
                            entry("fields", builder.use("field_infos")),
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
    from .pg_expr import BINARY_OPERATORS, JSON_KINDS, LITERALS, ORDERS, PREFIX_OPERATORS
    from .pg_schema import PRIMITIVES, USER_PRIMITIVES

    builder = library.builder

    def function_of(name):
        return builder.field(builder.use("function_" + name), "func")

    def type_of(name):
        return library.type_(name)

    def group(prefix, tags):
        return builder.record(*[entry(tag, function_of(prefix + "_" + tag)) for tag in tags])

    return builder.record(
        *exports_version(library, function_of, type_of, group),
        *exports_schema(library, function_of, type_of, group, USER_PRIMITIVES, lambda: []),
        entry("primitives", group("primitive", PRIMITIVES)),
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
                entry("tuple", function_of("expr_tuple")),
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
                entry("is_json", function_of("expr_is_json")),
                entry("window", function_of("expr_window")),
                entry("window_frame", function_of("window_frame")),
                entry("fixed_offset", function_of("fixed_offset")),
                entry("order_by_type", type_of("order_by")),
                entry("and", function_of("expr_and")),
                entry("or", function_of("expr_or")),
                entry("field_param", function_of("field_param")),
                entry("field_eq", function_of("eq_field")),
                entry("field_gt", function_of("gt_field")),
                entry("field_gte", function_of("gte_field")),
                entry("field_lt", function_of("lt_field")),
                entry("field_lte", function_of("lte_field")),
                entry("set_field", function_of("set_field")),
            ),
        ),
        *exports_operators(library, function_of, type_of, group, BINARY_OPERATORS, ORDERS, PREFIX_OPERATORS),
        entry("json_kind", group("json_kind", JSON_KINDS)),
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
                *[entry(tag, function_of("res_count_" + tag)) for tag, _ in RESULT_COUNTS],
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
                entry("fetch", function_of("select_fetch")),
                entry("lock", function_of("select_lock")),
                entry("lock_strength", group("lock_strength", [tag for tag, _ in LOCK_STRENGTHS])),
                entry("lock_wait", group("lock_wait", LOCK_WAITS)),
            ),
        ),
        *exports_select_body(library, function_of, type_of, group),
        entry(
            "insert_conflict",
            builder.record(
                entry("do_nothing", function_of("insert_conflict_do_nothing")),
                entry("do_nothing_on", function_of("insert_conflict_do_nothing_on")),
            ),
        ),
        entry(
            "insert_source",
            builder.record(
                entry("rows", function_of("insert_source_rows")), entry("select", function_of("insert_source_select"))
            ),
        ),
        entry("join_type", group("join_type", JOIN_TYPES)),
        entry(
            "source",
            builder.record(
                entry("named", function_of("named_source")),
                entry("empty", function_of("join_source_empty")),
                entry("table", function_of("join_source_table")),
                entry("table_id", function_of("join_source_table_id")),
                entry("subsel", function_of("join_source_subsel")),
                entry("lateral", function_of("join_source_lateral")),
                entry("func", function_of("join_source_func")),
                entry("join", function_of("join")),
                entry("join_type", type_of("join")),
                entry("named_type", type_of("named_source")),
            ),
        ),
        entry(
            "junction",
            builder.record(
                entry("new", function_of("junction")),
                *[entry(tag, function_of("junction_op_" + tag)) for tag, _ in JUNCTIONS],
            ),
        ),
        *exports_tail(library, function_of, type_of, group),
        entry("json_kind_type", type_of("json_kind")),
        *exports_results(library, function_of, type_of, group),
    )
