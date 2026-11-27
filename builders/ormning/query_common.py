"""Shared query-part builders of the good-ormning ports (sqlite, pg, mariadb): the clause and query builders the
dialects' `query/*.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..source_builder import entry
from .common import contains, text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import build, built, empty_binding, empty_built, path_push


def context_error(library, context, path, *message):
    return library.context_error_in(context, path, *message)


def table_ref_debug(library, table_reference):
    return library.concatenate("TableRef(", library.call("string_debug", table_reference), ")")


def binding_of_reference(library, field_reference):
    builder = library.builder
    return library.make_record(
        "binding",
        entry("id", builder.field(field_reference, "field_id")),
        entry("table_id", builder.field(field_reference, "table_id")),
    )


def returning_values(library):
    builder = library.builder
    context, path, scope, out, outputs, result_count = [library.argument_element(i) for i in range(6)]
    return [
        builder.let("fields", library.new_list("binding_type")),
        library.cell("i", library.int_(0)),
        library.each(
            outputs,
            "output",
            builder.module_builder.labeled(
                "returning_output",
                builder.sequence(
                    library.if_(library.less(library.int_(0), library.cell_value("i")), tokens_push(library, out, ",")),
                    builder.let(
                        "output_path",
                        path_push(library, path, "Returning ", library.to_string(library.cell_value("i"))),
                    ),
                    library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
                    *returning_one(
                        library,
                        context,
                        scope,
                        out,
                        lambda: library.accessor(context, "errs"),
                        lambda: binding_of_reference(library, builder.use("field_reference")),
                    ),
                ),
            ),
        ),
        returning_count_check(library, result_count, partial(context_error, library, context, path)),
        library.return_value(builder.use("fields")),
    ]


def lookup_table(library, context, table_id):
    builder = library.builder
    return builder.call_method(library.accessor(context, "tables"), "get", table_id)


def has_table(library, context, table_id):
    builder = library.builder
    return builder.call_method(library.accessor(context, "tables"), "has", table_id)


def field_info_of(library, context, field_reference):
    """The field info of the field reference `field_reference` in the context's tables, an option."""
    builder = library.builder
    return library.if_value(
        has_table(library, context, builder.field(field_reference, "table_id")),
        library.call(
            "table_info_field",
            builder.tuple(
                lookup_table(library, context, builder.field(field_reference, "table_id")),
                builder.field(field_reference, "field_id"),
            ),
        ),
        library.none("field_info"),
    )


def table_fields(library, info):
    builder = library.builder
    return library.block_value(
        builder.let("binding_types", library.new_list("binding_type")),
        library.each(
            library.accessor(info, "fields"),
            "table_field",
            library.push(
                builder.use("binding_types"),
                library.make_record(
                    "binding_type",
                    entry(
                        "binding",
                        library.make_record(
                            "binding",
                            entry("id", builder.field(builder.use("table_field"), "field_id")),
                            entry("table_id", builder.use("table_key")),
                        ),
                    ),
                    entry("type", builder.field(builder.use("table_field"), "type")),
                ),
            ),
        ),
        builder.use("binding_types"),
    )


def unknown_table(library, kind):
    return library.if_(
        library.not_(
            has_table(library, library.argument_element(1), library.accessor(library.argument_element(0), "get_table"))
        ),
        context_error(
            library,
            library.argument_element(1),
            library.argument_element(2),
            "Unknown table ",
            table_ref_debug(library, library.accessor(library.argument_element(0), "get_table")),
            " for " + kind,
        ),
        library.return_value(empty_built(library)),
    )


def aliased_scope(library, query, context):
    builder = library.builder
    return [
        builder.let("info", lookup_table(library, context, library.accessor(query, "get_table"))),
        builder.let("scope", library.call("scope_new")),
        library.each(
            library.accessor(builder.use("info"), "fields"),
            "table_field",
            library.call(
                "scope_put",
                builder.tuple(
                    builder.use("scope"),
                    library.make_record(
                        "binding",
                        entry("id", builder.field(builder.use("table_field"), "field_id")),
                        entry(
                            "table_id",
                            library.match(
                                library.accessor(query, "get_alias"),
                                "alias",
                                [("some", builder.use("alias")), ("none", library.accessor(query, "get_table"))],
                            ),
                        ),
                    ),
                    builder.field(builder.use("table_field"), "type"),
                ),
            ),
        ),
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
    ]


def extra_sources(library, query, context, path, field, segment):
    builder = library.builder
    return [
        builder.let("extra_sqls", library.new_list("str")),
        library.cell("source_index", library.int_(0)),
        library.each(
            library.accessor(query, "get_" + field),
            "extra_source",
            builder.let(
                "source_built",
                library.call(
                    "named_source_build",
                    builder.tuple(
                        context,
                        path_push(library, path, segment, library.to_string(library.cell_value("source_index"))),
                        builder.use("extra_source"),
                    ),
                ),
            ),
            library.cell_set("source_index", library.add(library.cell_value("source_index"), library.int_(1))),
            library.each(
                builder.field(builder.use("source_built"), "type"),
                "source_field",
                library.call(
                    "scope_put",
                    builder.tuple(
                        builder.use("scope"),
                        builder.field(builder.use("source_field"), "binding"),
                        builder.field(builder.use("source_field"), "type"),
                    ),
                ),
            ),
            library.push(builder.use("extra_sqls"), builder.field(builder.use("source_built"), "sql")),
        ),
    ]


def setter(library, object_name, name, field, spec, wrap=None):
    builder, module_builder = library.builder, library.module_builder
    library.method(
        object_name,
        name,
        spec,
        None,
        lambda: [module_builder.set(library.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def pusher(library, object_name, name, field, spec, wrap=None):
    builder = library.builder
    library.method(
        object_name,
        name,
        spec,
        None,
        lambda: [library.push(library.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def returning(library, expr, rename):
    return library.make_record("returning", entry("e", expr), entry("rename", rename))


def returning_field(library, field):
    return returning(library, library.call("expr_field", field), library.some("str", library.accessor(field, "id")))


def add_returns(library, object_name, field="returning"):
    builder = library.builder
    pusher(library, object_name, "return_", field, "expr", lambda expr: returning(library, expr, library.none("str")))
    pusher(library, object_name, "return_field", field, "field", lambda field: returning_field(library, field))
    library.method(
        object_name,
        "return_fields",
        ("list", "field"),
        None,
        lambda: [
            library.each(
                builder.use("arg"),
                "field",
                library.push(library.inner(field), returning_field(library, builder.use("field"))),
            )
        ],
    )
    library.method(
        object_name,
        "return_named",
        ("tup", "str", "expr"),
        None,
        lambda: [
            library.push(
                library.inner(field),
                returning(library, library.argument_element(1), library.some("str", library.argument_element(0))),
            )
        ],
    )
    library.method(
        object_name,
        "returns",
        ("list", "returning"),
        None,
        lambda: [
            library.each(builder.use("arg"), "returning", library.push(library.inner(field), builder.use("returning")))
        ],
    )


def field_references(library, list_):
    builder = library.builder
    return library.block_value(
        builder.let("field_references", library.new_list("field_ref")),
        library.each(
            list_,
            "field",
            library.push(builder.use("field_references"), library.call("field_to_ref", builder.use("field"))),
        ),
        builder.use("field_references"),
    )


def set_pairs(library, list_):
    builder = library.builder
    return library.block_value(
        builder.let("pairs", library.new_list("set_pair")),
        library.each(
            list_,
            "pair",
            library.push(
                builder.use("pairs"),
                library.make_record(
                    "set_pair",
                    entry("field", library.call("field_to_ref", library.tuple_element(builder.use("pair"), 0))),
                    entry("value", library.tuple_element(builder.use("pair"), 1)),
                ),
            ),
        ),
        builder.use("pairs"),
    )


def duplicate_check(library, kind, pair_key):
    """`pair_key`: the field getter of a set pair's field id."""
    builder = library.builder
    return [
        builder.let("seen", library.new_list("str")),
        library.each(
            library.argument_element(1),
            "pair",
            builder.let("field_id", library.accessor(library.tuple_element(builder.use("pair"), 0), pair_key)),
            library.if_(
                contains(library, builder.use("seen"), lambda element: element, builder.use("field_id")),
                library.panic("Duplicate field ", library.call("string_debug", builder.use("field_id")), " in " + kind),
            ),
            library.push(builder.use("seen"), builder.use("field_id")),
        ),
    ]


def build_query(library):
    builder = library.builder
    query = library.argument_element(1)
    return [
        *query_head(library, query),
        builder.let("returns", library.new_list("column")),
        builder.let(
            "single",
            library.and_(
                library.equal(library.length(builder.field(builder.use("body_built"), "type")), library.int_(1)),
                library.not_(library.is_some(builder.field(query, "res_name"))),
            ),
        ),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(builder.use("body_built"), "type"),
            "result_element",
            builder.module_builder.labeled(
                "result_column",
                builder.sequence(
                    builder.let("result_index", library.cell_value("i")),
                    library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
                    *column_checks(library, "errs"),
                ),
            ),
        ),
        query_errors(library, "errs"),
        library.return_value(
            library.variant(
                "query_res",
                "ok",
                library.make_record(
                    "query_out",
                    entry("name", builder.field(query, "name")),
                    entry("sql", builder.field(builder.use("body_built"), "sql")),
                    entry("args", library.accessor(builder.use("query_context"), "args")),
                    entry("returns", builder.use("returns")),
                    entry("res_count", builder.field(query, "res_count")),
                    entry("res_name", builder.field(query, "res_name")),
                ),
            )
        ),
    ]


def new_defaulted(library, object_name, source, fields):
    """`object_name`'s constructor over `fields` ((name, default) pairs, in order): `"src"` is `source`, `"false"`
    false, `("list", spec)` an empty list, `("opt", spec)` none."""

    def value(default):
        if default == "src":
            return source
        if default == "false":
            return library.false()
        kind, spec = default
        return library.new_list(spec) if kind == "list" else library.none(spec)

    return library.new(object_name, *[entry(name, value(default)) for name, default in fields])


def checked_boolean_clause(library, lets, out, context, path, clause, segment, expr, scope):
    """`<clause> <expr>` when the optional `expr` is set, `expr` checked to be a bool; `lets`: the let names of `expr`,
    its path and its build."""
    builder = library.builder
    expr_name, path_name, built_name = lets
    return builder.match_of(
        expr,
        expr_name,
        builder.sequence(),
        (
            "some",
            builder.sequence(
                tokens_push(library, out, clause),
                builder.let(path_name, path_push(library, path, segment)),
                builder.let(built_name, build(library, context, builder.use(path_name), scope, builder.use(expr_name))),
                library.call(
                    "check_bool",
                    builder.tuple(context, builder.use(path_name), builder.field(builder.use(built_name), "type")),
                ),
                tokens_push(library, out, builder.field(builder.use(built_name), "sql")),
            ),
        ),
    )


def where_clause(library, out, context, path, where, scope):
    return checked_boolean_clause(
        library, ("where_expr", "where_path", "where_built"), out, context, path, "where", "Where", where, scope
    )


def order_clause(library, out, context, path, orders, scope, segment):
    builder = library.builder
    return library.if_(
        library.less(library.int_(0), library.length(orders)),
        tokens_push(library, out, "order by"),
        library.cell("order_index", library.int_(0)),
        library.each(
            orders,
            "order_by",
            library.if_(
                library.less(library.int_(0), library.cell_value("order_index")), tokens_push(library, out, ",")
            ),
            builder.let(
                "order_built",
                library.build(
                    context,
                    path_push(library, path, segment, library.to_string(library.cell_value("order_index"))),
                    scope,
                    builder.field(builder.use("order_by"), "expr"),
                ),
            ),
            library.cell_set("order_index", library.add(library.cell_value("order_index"), library.int_(1))),
            tokens_push(library, out, builder.field(builder.use("order_built"), "sql")),
            tokens_push(library, out, library.call("order_sql", builder.field(builder.use("order_by"), "order"))),
        ),
    )


def extra_sql_list(library, keyword, counter):
    """`<keyword> <sql>, ...` of the extra sources' SQL (the let `extra_sqls`) into `out`."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), keyword),
        library.cell(counter, library.int_(0)),
        library.each(
            builder.use("extra_sqls"),
            "extra_sql",
            library.if_(
                library.less(library.int_(0), library.cell_value(counter)),
                tokens_push(library, builder.use("out"), ","),
            ),
            library.cell_set(counter, library.add(library.cell_value(counter), library.int_(1))),
            tokens_push(library, builder.use("out"), builder.use("extra_sql")),
        ),
    ]


def table_alias(library, query):
    """`as <alias>` of the statement `query`'s table into `out`."""
    builder = library.builder
    return builder.match_of(
        library.accessor(query, "get_alias"),
        "alias",
        builder.sequence(),
        (
            "some",
            builder.sequence(
                tokens_push(library, builder.use("out"), "as"),
                tokens_push_identifier(library, builder.use("out"), builder.use("alias")),
            ),
        ),
    )


def returning_tail(library, query, context, path, result_count):
    """The statement `query`'s `returning` clause into `out`, and the built statement."""
    builder = library.builder
    return [
        builder.let(
            "out_type",
            library.call(
                "returning_build",
                builder.tuple(
                    context,
                    path,
                    builder.use("scope"),
                    builder.use("out"),
                    library.accessor(query, "get_returning"),
                    result_count,
                ),
            ),
        ),
        library.return_value(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def update_build(library, after_table, where):
    """The crate's `Update::build`; `after_table(query)`: statements after the table (and alias), `where(out, context,
    path, where_, scope)`: the `where` clause."""
    builder = library.builder
    query, context, path, result_count = (
        library.argument_element(0),
        library.argument_element(1),
        library.argument_element(2),
        library.argument_element(3),
    )
    return [
        unknown_table(library, "update"),
        *aliased_scope(library, query, context),
        *extra_sources(library, query, context, path, "from", "From "),
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "update"),
        tokens_push_identifier(library, builder.use("out"), library.accessor(builder.use("info"), "sql_name")),
        table_alias(library, query),
        *after_table(query),
        library.call(
            "set_build",
            builder.tuple(
                context, path, builder.use("scope"), builder.use("out"), library.accessor(query, "get_values")
            ),
        ),
        library.if_(
            library.less(library.int_(0), library.length(builder.use("extra_sqls"))),
            *extra_sql_list(library, "from", "from_index"),
        ),
        where(builder.use("out"), context, path, library.accessor(query, "get_where_"), builder.use("scope")),
        *returning_tail(library, query, context, path, result_count),
    ]


def delete_build(library, after_table, using, where):
    """The crate's `Delete::build`; `after_table(query)` as in `update_build`, `using(context, path)`: the statements
    when there are extra sources, `where` as in `update_build`."""
    builder = library.builder
    query, context, path, result_count = (
        library.argument_element(0),
        library.argument_element(1),
        library.argument_element(2),
        library.argument_element(3),
    )
    return [
        unknown_table(library, "delete"),
        *aliased_scope(library, query, context),
        *extra_sources(library, query, context, path, "using", "Using "),
        builder.let("out", new_tokens(library)),
        builder.match_of(
            library.accessor(query, "get_with"),
            "with_clause",
            builder.sequence(),
            (
                "some",
                tokens_push(
                    library,
                    builder.use("out"),
                    library.call("with_build", builder.tuple(context, path, builder.use("with_clause"))),
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), "delete from"),
        tokens_push_identifier(library, builder.use("out"), library.accessor(builder.use("info"), "sql_name")),
        table_alias(library, query),
        *after_table(query),
        library.if_(library.less(library.int_(0), library.length(builder.use("extra_sqls"))), *using(context, path)),
        where(builder.use("out"), context, path, library.accessor(query, "get_where_"), builder.use("scope")),
        *returning_tail(library, query, context, path, result_count),
    ]


def insert_build(library, intro, conflict):
    """The crate's `Insert::build`; `intro(query_get)`: the statements up to the table name, `conflict(context, path,
    query_get, info, table_field)`: the statements of a set `on_conflict` (the let `on_conflict`)."""
    builder = library.builder
    query, context, path, result_count = (
        library.argument_element(0),
        library.argument_element(1),
        library.argument_element(2),
        library.argument_element(3),
    )

    def query_get(field):
        return library.accessor(query, "get_" + field)

    info = builder.use("info")

    def table_field(field_reference):
        return library.call("table_info_field", builder.tuple(info, builder.field(field_reference, "field_id")))

    def unknown_field(field_reference):
        return context_error(
            library,
            context,
            path,
            "Unknown field ",
            library.field_ref_debug(field_reference),
            " for insert into ",
            table_ref_debug(library, query_get("table")),
        )

    return [
        unknown_table(library, "insert"),
        builder.let("info", lookup_table(library, context, query_get("table"))),
        builder.let("table_key", query_get("table")),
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
                        entry("table_id", builder.use("table_key")),
                    ),
                    builder.field(builder.use("table_field"), "type"),
                ),
            ),
        ),
        builder.let("out", new_tokens(library)),
        *intro(query_get),
        tokens_push_identifier(library, builder.use("out"), library.accessor(info, "sql_name")),
        builder.let("columns", library.new_list("field_ref")),
        builder.let("rows", library.new_list(("list", "expr"))),
        builder.match_of(
            query_get("source"),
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
                    tokens_push(library, builder.use("out"), "("),
                    library.cell("good", library.true()),
                    library.cell("column_index", library.int_(0)),
                    library.each(
                        builder.field(builder.use("source"), "columns"),
                        "source_column",
                        library.if_(
                            library.less(library.int_(0), library.cell_value("column_index")),
                            tokens_push(library, builder.use("out"), ","),
                        ),
                        library.cell_set(
                            "column_index", library.add(library.cell_value("column_index"), library.int_(1))
                        ),
                        builder.match_of(
                            table_field(builder.use("source_column")),
                            "field_info",
                            None,
                            (
                                "none",
                                builder.sequence(
                                    unknown_field(builder.use("source_column")),
                                    library.cell_set("good", library.false()),
                                ),
                            ),
                            (
                                "some",
                                tokens_push_identifier(
                                    library, builder.use("out"), builder.field(builder.use("field_info"), "sql_name")
                                ),
                            ),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), ")"),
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
                                library.length(builder.field(builder.use("source"), "columns")),
                            )
                        ),
                        [
                            context_error(
                                library,
                                context,
                                path,
                                "Insert select returns ",
                                library.to_string(library.length(builder.field(builder.use("select_built"), "type"))),
                                " columns but ",
                                library.to_string(library.length(builder.field(builder.use("source"), "columns"))),
                                " columns were specified",
                            )
                        ],
                        [
                            library.if_(
                                library.cell_value("good"),
                                library.range_(
                                    library.length(builder.field(builder.use("select_built"), "type")),
                                    "element_index",
                                    builder.let(
                                        "field_info",
                                        library.unwrap(
                                            table_field(
                                                library.get(
                                                    builder.field(builder.use("source"), "columns"),
                                                    builder.use("element_index"),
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
                                        "check_assignable",
                                        builder.tuple(
                                            library.accessor(context, "errs"),
                                            path,
                                            builder.field(builder.use("field_info"), "type"),
                                            library.one_binding_type(
                                                builder.field(
                                                    library.get(
                                                        builder.field(builder.use("select_built"), "type"),
                                                        builder.use("element_index"),
                                                    ),
                                                    "type",
                                                )
                                            ),
                                            library.if_value(
                                                library.equal(
                                                    library.length(builder.use("select_returning")),
                                                    library.length(builder.field(builder.use("select_built"), "type")),
                                                ),
                                                library.some(
                                                    "expr",
                                                    builder.field(
                                                        library.get(
                                                            builder.use("select_returning"),
                                                            builder.use("element_index"),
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
                    tokens_push(library, builder.use("out"), builder.field(builder.use("select_built"), "sql")),
                ),
            ),
        ),
        library.if_(
            library.not_(library.is_tag(query_get("source"), ["select"])),
            builder.let("inserting", library.new_list("str")),
            builder.let("column_infos", library.new_list("field_info")),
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
                            library.if_else(
                                contains(
                                    library,
                                    builder.use("inserting"),
                                    lambda element: element,
                                    builder.field(builder.use("column"), "field_id"),
                                ),
                                [
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Duplicate field ",
                                        library.field_ref_debug(builder.use("column")),
                                        " in insert",
                                    )
                                ],
                                [
                                    library.push(
                                        builder.use("inserting"), builder.field(builder.use("column"), "field_id")
                                    )
                                ],
                            ),
                        ),
                    ),
                ),
            ),
            library.each(
                library.accessor(info, "fields"),
                "table_field",
                library.if_(
                    library.and_(
                        library.not_(builder.field(builder.use("table_field"), "type", "opt")),
                        library.not_(
                            library.is_tag(builder.field(builder.use("table_field"), "type", "type", "type"), ["auto"])
                        ),
                        library.not_(
                            contains(
                                library,
                                builder.use("inserting"),
                                lambda element: element,
                                builder.field(builder.use("table_field"), "field_id"),
                            )
                        ),
                    ),
                    context_error(
                        library,
                        context,
                        path,
                        "Field ",
                        library.field_ref_debug(
                            library.make_record(
                                "field_ref",
                                entry("field_id", builder.field(builder.use("table_field"), "field_id")),
                                entry("table_id", builder.use("table_key")),
                            )
                        ),
                        " is a non-optional field but is missing in insert",
                    ),
                ),
            ),
            library.if_(
                library.equal(library.length(builder.use("column_infos")), library.length(builder.use("columns"))),
                tokens_push(library, builder.use("out"), "("),
                library.cell("column_index", library.int_(0)),
                library.each(
                    builder.use("column_infos"),
                    "field_info",
                    library.if_(
                        library.less(library.int_(0), library.cell_value("column_index")),
                        tokens_push(library, builder.use("out"), ","),
                    ),
                    library.cell_set("column_index", library.add(library.cell_value("column_index"), library.int_(1))),
                    tokens_push_identifier(
                        library, builder.use("out"), builder.field(builder.use("field_info"), "sql_name")
                    ),
                ),
                tokens_push(library, builder.use("out"), ") values"),
                library.cell("row_counter", library.int_(0)),
                library.each(
                    builder.use("rows"),
                    "row",
                    builder.module_builder.labeled(
                        "insert_row",
                        builder.sequence(
                            builder.let("row_index", library.cell_value("row_counter")),
                            library.cell_set(
                                "row_counter", library.add(library.cell_value("row_counter"), library.int_(1))
                            ),
                            library.if_(
                                library.less(library.int_(0), builder.use("row_index")),
                                tokens_push(library, builder.use("out"), ","),
                            ),
                            library.if_(
                                library.not_(
                                    library.equal(
                                        library.length(builder.use("row")), library.length(builder.use("column_infos"))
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
                            tokens_push(library, builder.use("out"), "("),
                            library.range_(
                                library.length(builder.use("row")),
                                "value_index",
                                library.if_(
                                    library.less(library.int_(0), builder.use("value_index")),
                                    tokens_push(library, builder.use("out"), ","),
                                ),
                                builder.let("value", library.get(builder.use("row"), builder.use("value_index"))),
                                builder.let(
                                    "field_info", library.get(builder.use("column_infos"), builder.use("value_index"))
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
                                        library.field_ref_debug(
                                            library.get(builder.use("columns"), builder.use("value_index"))
                                        ),
                                        ")",
                                    ),
                                ),
                                builder.let(
                                    "value_built",
                                    library.build(
                                        context, builder.use("value_path"), builder.use("scope"), builder.use("value")
                                    ),
                                ),
                                library.call(
                                    "check_assignable",
                                    builder.tuple(
                                        library.accessor(context, "errs"),
                                        builder.use("value_path"),
                                        builder.field(builder.use("field_info"), "type"),
                                        builder.field(builder.use("value_built"), "type"),
                                        library.some("expr", builder.use("value")),
                                    ),
                                ),
                                tokens_push(
                                    library, builder.use("out"), builder.field(builder.use("value_built"), "sql")
                                ),
                            ),
                            tokens_push(library, builder.use("out"), ")"),
                        ),
                    ),
                ),
            ),
        ),
        builder.match_of(
            query_get("on_conflict"),
            "on_conflict",
            builder.sequence(),
            ("some", builder.sequence(*conflict(context, path, query_get, info, table_field))),
        ),
        builder.let(
            "out_type",
            library.call(
                "returning_build",
                builder.tuple(
                    context, path, builder.use("scope"), builder.use("out"), query_get("returning"), result_count
                ),
            ),
        ),
        library.return_value(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def conflict_target(library, context, path, query_get, table_field):
    """`on conflict (<field>, ...)` of the conflict target fields (the let `conflict_fields`)."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), "on conflict"),
        library.if_(
            library.less(library.int_(0), library.length(builder.use("conflict_fields"))),
            tokens_push(library, builder.use("out"), "("),
            library.cell("column_index", library.int_(0)),
            library.each(
                builder.use("conflict_fields"),
                "field_reference",
                library.if_(
                    library.less(library.int_(0), library.cell_value("column_index")),
                    tokens_push(library, builder.use("out"), ","),
                ),
                library.cell_set("column_index", library.add(library.cell_value("column_index"), library.int_(1))),
                builder.match_of(
                    table_field(builder.use("field_reference")),
                    "field_info",
                    None,
                    (
                        "some",
                        tokens_push_identifier(
                            library, builder.use("out"), builder.field(builder.use("field_info"), "sql_name")
                        ),
                    ),
                    (
                        "none",
                        context_error(
                            library,
                            context,
                            path,
                            "Unknown field ",
                            library.field_ref_debug(builder.use("field_reference")),
                            " in conflict target for insert into ",
                            table_ref_debug(library, query_get("table")),
                        ),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), ")"),
        ),
    ]


def conflict_update(library, context, path, query_get, info):
    """`do update set ...` of the set pairs (the let `set_pairs`), `excluded` bound to the inserted row."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), "do update"),
        builder.let("set_scope", library.call("scope_clone", builder.use("scope"))),
        library.each(
            library.accessor(info, "fields"),
            "table_field",
            library.call(
                "scope_put",
                builder.tuple(
                    builder.use("set_scope"),
                    library.make_record(
                        "binding",
                        entry("id", builder.field(builder.use("table_field"), "field_id")),
                        entry("table_id", library.string("excluded")),
                    ),
                    builder.field(builder.use("table_field"), "type"),
                ),
            ),
        ),
        builder.call_method(
            library.accessor(context, "table_aliases"),
            "put",
            builder.tuple(library.string("excluded"), query_get("table")),
        ),
        library.call(
            "set_build",
            builder.tuple(context, path, builder.use("set_scope"), builder.use("out"), builder.use("set_pairs")),
        ),
    ]


def query_head(library, query):
    """The query `query`'s errors (`errs`), context (`query_context`), path (`query_path`) and built body
    (`body_built`)."""
    builder = library.builder
    return [
        builder.let("errs", library.call("errs_new")),
        builder.let(
            "query_context",
            library.call(
                "query_context_new",
                builder.tuple(builder.use("errs"), library.call("version_tables_info", library.argument_element(0))),
            ),
        ),
        builder.let("query_path", library.new_list("str", library.concatenate("Query ", builder.field(query, "name")))),
        builder.let(
            "body_built",
            library.call(
                "query_body_build",
                builder.tuple(
                    builder.field(query, "body"),
                    builder.use("query_context"),
                    builder.use("query_path"),
                    builder.field(query, "res_count"),
                ),
            ),
        ),
    ]


def column_checks(library, errors_name):
    """The result element `result_element` (index `result_index`) named, its name unique unless the result is
    `single`, pushed to `returns`; `errors_name`: the let of the errors."""
    builder = library.builder
    return [
        builder.let("result_name", builder.field(builder.use("result_element"), "binding", "id")),
        library.if_(
            library.equal(builder.use("result_name"), library.string("")),
            library.call_method(
                builder.use(errors_name),
                "err",
                builder.tuple(
                    builder.use("query_path"),
                    library.concatenate(
                        "Result element ",
                        library.to_string(builder.use("result_index")),
                        " has no name; name it using `rename` if this is intentional",
                    ),
                ),
            ),
            builder.module_builder.return_label("result_column"),
        ),
        library.if_(
            library.and_(
                library.not_(builder.use("single")),
                contains(
                    library,
                    builder.use("returns"),
                    lambda column: builder.field(column, "name"),
                    builder.use("result_name"),
                ),
            ),
            library.call_method(
                builder.use(errors_name),
                "err",
                builder.tuple(
                    builder.use("query_path"),
                    library.concatenate(
                        "Result element ",
                        library.to_string(builder.use("result_index")),
                        " has name ",
                        builder.use("result_name"),
                        " which is already used by another result element; rename it using `as`",
                    ),
                ),
            ),
            builder.module_builder.return_label("result_column"),
        ),
        library.push(
            builder.use("returns"),
            library.make_record(
                "column",
                entry("name", builder.use("result_name")),
                entry("type", builder.field(builder.use("result_element"), "type")),
            ),
        ),
    ]


def query_errors(library, errors_name):
    """Return the errors (the let `errors_name`), if any."""
    builder = library.builder
    return library.if_(
        library.less(library.int_(0), library.length(library.accessor(builder.use(errors_name), "messages"))),
        library.return_value(
            library.variant("query_res", "err", library.accessor(builder.use(errors_name), "messages"))
        ),
    )


def returning_name(library, out, field_binding):
    """The let `name`: the binding of the returned `output` (its rename, written to `out` as `as <rename>`, or its
    field's, `field_binding()` over the field ref `field_reference`)."""
    builder = library.builder
    return builder.let(
        "name",
        library.match(
            builder.field(builder.use("output"), "rename"),
            "rename",
            [
                (
                    "some",
                    library.block_value(
                        tokens_push(library, out, "as"),
                        tokens_push_identifier(library, out, builder.use("rename")),
                        library.make_record(
                            "binding", entry("id", builder.use("rename")), entry("table_id", library.string(""))
                        ),
                    ),
                ),
                (
                    "none",
                    library.match(
                        library.accessor(builder.field(builder.use("output"), "e"), "view"),
                        "field_reference",
                        [("field", field_binding())],
                        empty_binding(library),
                    ),
                ),
            ],
        ),
    )


def returning_count_check(library, result_count, report_error):
    """The returned `fields` checked against the result count `result_count` (`report_error(*message)` an error)."""
    builder = library.builder
    return library.match(
        result_count,
        "_",
        [
            (
                "none",
                library.if_(
                    library.less(library.int_(0), library.length(builder.use("fields"))),
                    report_error("Query has returning values but result count is None"),
                ),
            ),
        ],
        library.if_(
            library.equal(library.length(builder.use("fields")), library.int_(0)),
            report_error(
                "Query has no returning values but result count is ", library.call("res_count_debug", result_count)
            ),
        ),
    )


def exports_schema(library, function_of, type_of, group, user_primitives, table_extra):
    """`exports` entries: the schema object constructors; `table_extra()`: the dialect's extra `table` entries (after
    `field`)."""
    builder = library.builder
    return [
        entry(
            "table",
            builder.record(
                entry("type", type_of("table")),
                entry("field", function_of("table_field")),
                *table_extra(),
                entry("index", function_of("table_index")),
                entry("unique_index", function_of("table_unique_index")),
                entry("primary_key", function_of("table_primary_key")),
                entry("foreign_key", function_of("table_foreign_key")),
                entry("renamed_from", function_of("table_renamed_from")),
            ),
        ),
        entry(
            "field",
            builder.record(entry("type", type_of("field")), entry("renamed_from", function_of("field_renamed_from"))),
        ),
        entry(
            "index",
            builder.record(entry("type", type_of("index")), entry("renamed_from", function_of("index_renamed_from"))),
        ),
        entry(
            "constraint",
            builder.record(
                entry("type", type_of("constraint")), entry("renamed_from", function_of("constraint_renamed_from"))
            ),
        ),
        entry(
            "custom_type",
            builder.record(
                entry("type", type_of("custom_type")),
                entry("renamed_from", function_of("custom_type_renamed_from")),
                entry("field_type", function_of("custom_type_field_type")),
            ),
        ),
        entry(
            "types",
            builder.record(
                entry("type", type_of("type")),
                entry("primitive", type_of("type_prim")),
                entry("opt", function_of("type_opt")),
                entry("arr", function_of("type_arr")),
                *[entry(name, function_of("type_" + name)) for name in user_primitives],
            ),
        ),
    ]


def exports_fields(library, function_of, type_of, group, user_primitives):
    """`exports` entries: the field constructors."""
    builder = library.builder
    return [
        entry(
            "fields",
            builder.record(
                entry("type", type_of("field_type")),
                entry("opt", function_of("field_opt")),
                entry("migrate_fill", function_of("field_migrate_fill")),
                *[entry(name, function_of("field_" + name)) for name in user_primitives],
            ),
        ),
    ]


def exports_frames(library, function_of, type_of, group):
    """`exports` entries: the window frame constructors."""
    return [
        entry("frame_type", group("frame_type", ["groups", "range", "rows"])),
        entry("frame_exclude", group("frame_exclude", ["current_row", "group", "no_others", "ties"])),
        entry(
            "frame_bound",
            group(
                "frame_bound", ["current_row", "following", "preceding", "unbounded_following", "unbounded_preceding"]
            ),
        ),
    ]


def exports_select_body(library, function_of, type_of, group):
    """`exports` entries: the select body and shared statement constructors."""
    builder = library.builder
    return [
        entry(
            "select_body",
            builder.record(
                entry("type", type_of("select_body")),
                entry("new", function_of("new_select_body")),
                entry("new_from", function_of("new_select_body_from")),
                entry("body", function_of("body_select_body")),
            ),
        ),
        *[
            entry(
                kind,
                builder.record(
                    entry("type", type_of(kind)),
                    entry("new", function_of("new_" + kind)),
                    entry("build_query", function_of(kind + "_build_query")),
                    entry("build_query_named_res", function_of(kind + "_build_query_named_res")),
                    entry("build_migration", function_of(kind + "_build_migration")),
                    entry("body", function_of("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
    ]


def exports_tail(library, function_of, type_of, group):
    """`exports` entries: the CTE, returning and migration constructors and the remaining types."""
    builder = library.builder
    return [
        entry("cte", builder.record(entry("type", type_of("cte")), entry("new", function_of("cte_new")))),
        entry("with", function_of("with_new")),
        entry("returning", function_of("returning")),
        entry("migrate", function_of("migrate")),
        entry("build_query", function_of("build_query")),
        entry("type_debug", function_of("type_debug")),
        entry("order_type", type_of("order")),
        entry("window_frame_type", type_of("window_frame")),
        entry("frame_bound_type", type_of("frame_bound")),
        entry("frame_exclude_type", type_of("frame_exclude")),
    ]


def exports_version(library, function_of, type_of, group):
    """`exports` entries: the version constructors."""
    builder = library.builder
    return [
        entry(
            "version",
            builder.record(
                entry("type", type_of("version")),
                entry("new", function_of("version_new")),
                entry("table", function_of("version_table")),
                entry("custom_type", function_of("version_custom_type")),
                entry("build", function_of("version_build")),
            ),
        ),
    ]


def exports_operators(library, function_of, type_of, group, binary_operators, orders, prefix_operators):
    """`exports` entries: the operator and order enums."""
    return [
        entry("bin_op", group("bin_op", [tag for tag, _ in binary_operators])),
        entry("prefix_op", group("prefix_op", [tag for tag, _, _ in prefix_operators])),
        entry("order", group("order", [tag for tag, _ in orders])),
    ]


def exports_results(library, function_of, type_of, group):
    """`exports` entries: the result types."""
    builder = library.builder
    return [
        entry("query_res", builder.record(entry("type", type_of("query_res")))),
        entry("migration_res", builder.record(entry("type", type_of("migration_res")))),
    ]


def returning_one(library, context, scope, out, errors_of, field_binding):
    """The returned `output` (path `output_path`) built, checked scalar (`errors_of()` the errors; else leaving the
    label `returning_output`), written to `out` and pushed to `fields` (`field_binding` as in `returning_name`)."""
    builder = library.builder
    return [
        builder.let(
            "output_built",
            build(library, context, builder.use("output_path"), scope, builder.field(builder.use("output"), "e")),
        ),
        builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(
                    errors_of(), builder.use("output_path"), builder.field(builder.use("output_built"), "type")
                ),
            ),
            "scalar_type",
            None,
            ("none", builder.module_builder.return_label("returning_output")),
            (
                "some",
                builder.sequence(
                    tokens_push(library, out, builder.field(builder.use("output_built"), "sql")),
                    returning_name(library, out, field_binding),
                    library.push(
                        builder.use("fields"),
                        library.make_record(
                            "binding_type",
                            entry("binding", builder.use("name")),
                            entry("type", builder.use("scalar_type")),
                        ),
                    ),
                ),
            ),
        ),
    ]


def join_scope_add(builder, library, optional_type):
    """The crate's per-join-type scope update (`select.rs`/`select_body.rs` `match je.type_`): the body of the
    library function `join_scope_add((scope, join_type, new_fields))`, `optional_type` a binding type made optional."""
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
                ("left", library.each(new_fields, "new_field", put(optional_type(builder.use("new_field"))))),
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
                        library.each(new_fields, "new_field", put(optional_type(builder.use("new_field")))),
                    ),
                ),
            ],
        )
    ]
