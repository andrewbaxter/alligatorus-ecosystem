"""Shared query-part builders of the good-ormning ports (sqlite, pg, mariadb): the clause and query builders the
dialects' `query/*.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import entry
from .common import contains, text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import build, built, empty_binding, empty_built, path_push


def context_error(library, context, path, *message):
    return library.context_error_in(context, path, *message)


def table_ref_debug(library, table_reference):
    return library.cat("TableRef(", library.call("string_debug", table_reference), ")")


def binding_of_reference(library, field_reference):
    builder = library.builder
    return library.mk(
        "binding",
        entry("id", builder.field(field_reference, "field_id")),
        entry("table_id", builder.field(field_reference, "table_id")),
    )


def returning_values(library):
    builder = library.builder
    context, path, scope, out, outputs, result_count = [library.a(i) for i in range(6)]
    return [
        builder.let("fields", library.new_list("binding_type")),
        library.cell("i", library.int_(0)),
        library.each(
            outputs,
            "r",
            builder.module_builder.labeled(
                "ro",
                builder.sequence(
                    library.if_(library.lt(library.int_(0), library.cv("i")), tokens_push(library, out, ",")),
                    builder.let("rpath", path_push(library, path, "Returning ", library.to_s(library.cv("i")))),
                    library.cset("i", library.add(library.cv("i"), library.int_(1))),
                    *returning_one(
                        library,
                        context,
                        scope,
                        out,
                        lambda: library.g(context, "errs"),
                        lambda: binding_of_reference(library, builder.use("fv")),
                    ),
                ),
            ),
        ),
        returning_count_check(library, result_count, partial(context_error, library, context, path)),
        library.ret(builder.use("fields")),
    ]


def lookup_table(library, context, table_id):
    builder = library.builder
    return builder.call_method(library.g(context, "tables"), "get", table_id)


def has_table(library, context, table_id):
    builder = library.builder
    return builder.call_method(library.g(context, "tables"), "has", table_id)


def field_info_of(library, context, field_reference):
    """The field info of the field reference `field_reference` in the context's tables, an option."""
    builder = library.builder
    return library.cond(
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
        builder.let("tfs", library.new_list("binding_type")),
        library.each(
            library.g(info, "fields"),
            "tf",
            library.push(
                builder.use("tfs"),
                library.mk(
                    "binding_type",
                    entry(
                        "binding",
                        library.mk(
                            "binding",
                            entry("id", builder.field(builder.use("tf"), "field_id")),
                            entry("table_id", builder.use("tkey")),
                        ),
                    ),
                    entry("type", builder.field(builder.use("tf"), "type")),
                ),
            ),
        ),
        builder.use("tfs"),
    )


def unknown_table(library, kind):
    return library.if_(
        library.not_(has_table(library, library.a(1), library.g(library.a(0), "get_table"))),
        context_error(
            library,
            library.a(1),
            library.a(2),
            "Unknown table ",
            table_ref_debug(library, library.g(library.a(0), "get_table")),
            " for " + kind,
        ),
        library.ret(empty_built(library)),
    )


def aliased_scope(library, query, context):
    builder = library.builder
    return [
        builder.let("info", lookup_table(library, context, library.g(query, "get_table"))),
        builder.let("scope", library.call("scope_new")),
        library.each(
            library.g(builder.use("info"), "fields"),
            "tf",
            library.call(
                "scope_put",
                builder.tuple(
                    builder.use("scope"),
                    library.mk(
                        "binding",
                        entry("id", builder.field(builder.use("tf"), "field_id")),
                        entry(
                            "table_id",
                            library.match(
                                library.g(query, "get_alias"),
                                "al",
                                [("some", builder.use("al")), ("none", library.g(query, "get_table"))],
                            ),
                        ),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.match_of(
            library.g(query, "get_alias"),
            "al",
            builder.sequence(),
            (
                "some",
                builder.call_method(
                    library.g(context, "table_aliases"),
                    "put",
                    builder.tuple(builder.use("al"), library.g(query, "get_table")),
                ),
            ),
        ),
    ]


def extra_sources(library, query, context, path, field, segment):
    builder = library.builder
    return [
        builder.let("extra_sqls", library.new_list("str")),
        library.cell("xi", library.int_(0)),
        library.each(
            library.g(query, "get_" + field),
            "xs",
            builder.let(
                "xb",
                library.call(
                    "named_source_build",
                    builder.tuple(
                        context, path_push(library, path, segment, library.to_s(library.cv("xi"))), builder.use("xs")
                    ),
                ),
            ),
            library.cset("xi", library.add(library.cv("xi"), library.int_(1))),
            library.each(
                builder.field(builder.use("xb"), "type"),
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
            library.push(builder.use("extra_sqls"), builder.field(builder.use("xb"), "sql")),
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
    return library.mk("returning", entry("e", expr), entry("rename", rename))


def returning_field(library, field):
    return returning(library, library.call("expr_field", field), library.some("str", library.g(field, "id")))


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
                builder.use("arg"), "f", library.push(library.inner(field), returning_field(library, builder.use("f")))
            )
        ],
    )
    library.method(
        object_name,
        "return_named",
        ("tup", "str", "expr"),
        None,
        lambda: [
            library.push(library.inner(field), returning(library, library.a(1), library.some("str", library.a(0))))
        ],
    )
    library.method(
        object_name,
        "returns",
        ("list", "returning"),
        None,
        lambda: [library.each(builder.use("arg"), "r", library.push(library.inner(field), builder.use("r")))],
    )


def field_references(library, list_):
    builder = library.builder
    return library.block_value(
        builder.let("frs", library.new_list("field_ref")),
        library.each(list_, "frf", library.push(builder.use("frs"), library.call("field_to_ref", builder.use("frf")))),
        builder.use("frs"),
    )


def set_pairs(library, list_):
    builder = library.builder
    return library.block_value(
        builder.let("sps", library.new_list("set_pair")),
        library.each(
            list_,
            "spx",
            library.push(
                builder.use("sps"),
                library.mk(
                    "set_pair",
                    entry("field", library.call("field_to_ref", library.tuple_element(builder.use("spx"), 0))),
                    entry("value", library.tuple_element(builder.use("spx"), 1)),
                ),
            ),
        ),
        builder.use("sps"),
    )


def duplicate_check(library, kind, pair_key):
    """`pair_key`: the field getter of a set pair's field id."""
    builder = library.builder
    return [
        builder.let("seen", library.new_list("str")),
        library.each(
            library.a(1),
            "pv",
            builder.let("fid", library.g(library.tuple_element(builder.use("pv"), 0), pair_key)),
            library.if_(
                contains(library, builder.use("seen"), lambda element: element, builder.use("fid")),
                library.panic("Duplicate field ", library.call("string_debug", builder.use("fid")), " in " + kind),
            ),
            library.push(builder.use("seen"), builder.use("fid")),
        ),
    ]


def build_query(library):
    builder = library.builder
    query = library.a(1)
    return [
        *query_head(library, query),
        builder.let("returns", library.new_list("column")),
        builder.let(
            "single",
            library.and_(
                library.eq(library.len_(builder.field(builder.use("res"), "type")), library.int_(1)),
                library.not_(library.is_some(builder.field(query, "res_name"))),
            ),
        ),
        library.cell("i", library.int_(0)),
        library.each(
            builder.field(builder.use("res"), "type"),
            "rt",
            builder.module_builder.labeled(
                "rl",
                builder.sequence(
                    builder.let("ri", library.cv("i")),
                    library.cset("i", library.add(library.cv("i"), library.int_(1))),
                    *column_checks(library, "errs"),
                ),
            ),
        ),
        query_errors(library, "errs"),
        library.ret(
            library.variant(
                "query_res",
                "ok",
                library.mk(
                    "query_out",
                    entry("name", builder.field(query, "name")),
                    entry("sql", builder.field(builder.use("res"), "sql")),
                    entry("args", library.g(builder.use("qc"), "args")),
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
    return checked_boolean_clause(library, ("wh", "wpath", "wb"), out, context, path, "where", "Where", where, scope)


def order_clause(library, out, context, path, orders, scope, segment):
    builder = library.builder
    return library.if_(
        library.lt(library.int_(0), library.len_(orders)),
        tokens_push(library, out, "order by"),
        library.cell("oi", library.int_(0)),
        library.each(
            orders,
            "ob",
            library.if_(library.lt(library.int_(0), library.cv("oi")), tokens_push(library, out, ",")),
            builder.let(
                "obb",
                library.build(
                    context,
                    path_push(library, path, segment, library.to_s(library.cv("oi"))),
                    scope,
                    builder.field(builder.use("ob"), "expr"),
                ),
            ),
            library.cset("oi", library.add(library.cv("oi"), library.int_(1))),
            tokens_push(library, out, builder.field(builder.use("obb"), "sql")),
            tokens_push(library, out, library.call("order_sql", builder.field(builder.use("ob"), "order"))),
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
            "xsql",
            library.if_(
                library.lt(library.int_(0), library.cv(counter)), tokens_push(library, builder.use("out"), ",")
            ),
            library.cset(counter, library.add(library.cv(counter), library.int_(1))),
            tokens_push(library, builder.use("out"), builder.use("xsql")),
        ),
    ]


def table_alias(library, query):
    """`as <alias>` of the statement `query`'s table into `out`."""
    builder = library.builder
    return builder.match_of(
        library.g(query, "get_alias"),
        "al",
        builder.sequence(),
        (
            "some",
            builder.sequence(
                tokens_push(library, builder.use("out"), "as"),
                tokens_push_identifier(library, builder.use("out"), builder.use("al")),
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
                    library.g(query, "get_returning"),
                    result_count,
                ),
            ),
        ),
        library.ret(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def update_build(library, after_table, where):
    """The crate's `Update::build`; `after_table(query)`: statements after the table (and alias), `where(out, context,
    path, where_, scope)`: the `where` clause."""
    builder = library.builder
    query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)
    return [
        unknown_table(library, "update"),
        *aliased_scope(library, query, context),
        *extra_sources(library, query, context, path, "from", "From "),
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "update"),
        tokens_push_identifier(library, builder.use("out"), library.g(builder.use("info"), "sql_name")),
        table_alias(library, query),
        *after_table(query),
        library.call(
            "set_build",
            builder.tuple(context, path, builder.use("scope"), builder.use("out"), library.g(query, "get_values")),
        ),
        library.if_(
            library.lt(library.int_(0), library.len_(builder.use("extra_sqls"))), *extra_sql_list(library, "from", "fi")
        ),
        where(builder.use("out"), context, path, library.g(query, "get_where_"), builder.use("scope")),
        *returning_tail(library, query, context, path, result_count),
    ]


def delete_build(library, after_table, using, where):
    """The crate's `Delete::build`; `after_table(query)` as in `update_build`, `using(context, path)`: the statements
    when there are extra sources, `where` as in `update_build`."""
    builder = library.builder
    query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)
    return [
        unknown_table(library, "delete"),
        *aliased_scope(library, query, context),
        *extra_sources(library, query, context, path, "using", "Using "),
        builder.let("out", new_tokens(library)),
        builder.match_of(
            library.g(query, "get_with"),
            "w",
            builder.sequence(),
            (
                "some",
                tokens_push(
                    library,
                    builder.use("out"),
                    library.call("with_build", builder.tuple(context, path, builder.use("w"))),
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), "delete from"),
        tokens_push_identifier(library, builder.use("out"), library.g(builder.use("info"), "sql_name")),
        table_alias(library, query),
        *after_table(query),
        library.if_(library.lt(library.int_(0), library.len_(builder.use("extra_sqls"))), *using(context, path)),
        where(builder.use("out"), context, path, library.g(query, "get_where_"), builder.use("scope")),
        *returning_tail(library, query, context, path, result_count),
    ]


def insert_build(library, intro, conflict):
    """The crate's `Insert::build`; `intro(query_get)`: the statements up to the table name, `conflict(context, path,
    query_get, info, table_field)`: the statements of a set `on_conflict` (the let `oc`)."""
    builder = library.builder
    query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)

    def query_get(field):
        return library.g(query, "get_" + field)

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
        builder.let("tkey", query_get("table")),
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
                        entry("table_id", builder.use("tkey")),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.let("out", new_tokens(library)),
        *intro(query_get),
        tokens_push_identifier(library, builder.use("out"), library.g(info, "sql_name")),
        builder.let("columns", library.new_list("field_ref")),
        builder.let("rows", library.new_list(("list", "expr"))),
        builder.match_of(
            query_get("source"),
            "src",
            None,
            (
                "values",
                builder.sequence(
                    builder.let("row", library.new_list("expr")),
                    library.each(
                        builder.use("src"),
                        "sv",
                        library.push(builder.use("columns"), builder.field(builder.use("sv"), "field")),
                        library.push(builder.use("row"), builder.field(builder.use("sv"), "value")),
                    ),
                    library.push(builder.use("rows"), builder.use("row")),
                ),
            ),
            (
                "rows",
                builder.sequence(
                    library.each(
                        builder.field(builder.use("src"), "columns"),
                        "sc",
                        library.push(builder.use("columns"), builder.use("sc")),
                    ),
                    library.each(
                        builder.field(builder.use("src"), "rows"),
                        "sr",
                        library.push(builder.use("rows"), builder.use("sr")),
                    ),
                ),
            ),
            (
                "select",
                builder.sequence(
                    tokens_push(library, builder.use("out"), "("),
                    library.cell("good", library.true()),
                    library.cell("ci", library.int_(0)),
                    library.each(
                        builder.field(builder.use("src"), "columns"),
                        "sc",
                        library.if_(
                            library.lt(library.int_(0), library.cv("ci")), tokens_push(library, builder.use("out"), ",")
                        ),
                        library.cset("ci", library.add(library.cv("ci"), library.int_(1))),
                        builder.match_of(
                            table_field(builder.use("sc")),
                            "fi",
                            None,
                            (
                                "none",
                                builder.sequence(
                                    unknown_field(builder.use("sc")), library.cset("good", library.false())
                                ),
                            ),
                            (
                                "some",
                                tokens_push_identifier(
                                    library, builder.use("out"), builder.field(builder.use("fi"), "sql_name")
                                ),
                            ),
                        ),
                    ),
                    tokens_push(library, builder.use("out"), ")"),
                    builder.let("ssel", builder.field(builder.use("src"), "select")),
                    builder.let(
                        "sb",
                        library.call(
                            "select_build",
                            builder.tuple(
                                builder.use("ssel"),
                                context,
                                path_push(library, path, "Insert select"),
                                library.variant("res_count", "many"),
                            ),
                        ),
                    ),
                    library.ifel(
                        library.not_(
                            library.eq(
                                library.len_(builder.field(builder.use("sb"), "type")),
                                library.len_(builder.field(builder.use("src"), "columns")),
                            )
                        ),
                        [
                            context_error(
                                library,
                                context,
                                path,
                                "Insert select returns ",
                                library.to_s(library.len_(builder.field(builder.use("sb"), "type"))),
                                " columns but ",
                                library.to_s(library.len_(builder.field(builder.use("src"), "columns"))),
                                " columns were specified",
                            )
                        ],
                        [
                            library.if_(
                                library.cv("good"),
                                library.range_(
                                    library.len_(builder.field(builder.use("sb"), "type")),
                                    "k",
                                    builder.let(
                                        "fi",
                                        library.unwrap(
                                            table_field(
                                                library.get(
                                                    builder.field(builder.use("src"), "columns"), builder.use("k")
                                                )
                                            ),
                                            "insert column",
                                        ),
                                    ),
                                    builder.let("srets", library.g(builder.use("ssel"), "get_returning")),
                                    library.call(
                                        "check_assignable",
                                        builder.tuple(
                                            library.g(context, "errs"),
                                            path,
                                            builder.field(builder.use("fi"), "type"),
                                            library.one_binding_type(
                                                builder.field(
                                                    library.get(
                                                        builder.field(builder.use("sb"), "type"), builder.use("k")
                                                    ),
                                                    "type",
                                                )
                                            ),
                                            library.cond(
                                                library.eq(
                                                    library.len_(builder.use("srets")),
                                                    library.len_(builder.field(builder.use("sb"), "type")),
                                                ),
                                                library.some(
                                                    "expr",
                                                    builder.field(
                                                        library.get(builder.use("srets"), builder.use("k")), "e"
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
                    tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                ),
            ),
        ),
        library.if_(
            library.not_(library.is_tag(query_get("source"), ["select"])),
            builder.let("inserting", library.new_list("str")),
            builder.let("column_infos", library.new_list("field_info")),
            library.each(
                builder.use("columns"),
                "col",
                builder.match_of(
                    table_field(builder.use("col")),
                    "fi",
                    None,
                    ("none", unknown_field(builder.use("col"))),
                    (
                        "some",
                        builder.sequence(
                            library.push(builder.use("column_infos"), builder.use("fi")),
                            library.ifel(
                                contains(
                                    library,
                                    builder.use("inserting"),
                                    lambda element: element,
                                    builder.field(builder.use("col"), "field_id"),
                                ),
                                [
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Duplicate field ",
                                        library.field_ref_debug(builder.use("col")),
                                        " in insert",
                                    )
                                ],
                                [library.push(builder.use("inserting"), builder.field(builder.use("col"), "field_id"))],
                            ),
                        ),
                    ),
                ),
            ),
            library.each(
                library.g(info, "fields"),
                "tf",
                library.if_(
                    library.and_(
                        library.not_(builder.field(builder.use("tf"), "type", "opt")),
                        library.not_(
                            library.is_tag(builder.field(builder.use("tf"), "type", "type", "type"), ["auto"])
                        ),
                        library.not_(
                            contains(
                                library,
                                builder.use("inserting"),
                                lambda element: element,
                                builder.field(builder.use("tf"), "field_id"),
                            )
                        ),
                    ),
                    context_error(
                        library,
                        context,
                        path,
                        "Field ",
                        library.field_ref_debug(
                            library.mk(
                                "field_ref",
                                entry("field_id", builder.field(builder.use("tf"), "field_id")),
                                entry("table_id", builder.use("tkey")),
                            )
                        ),
                        " is a non-optional field but is missing in insert",
                    ),
                ),
            ),
            library.if_(
                library.eq(library.len_(builder.use("column_infos")), library.len_(builder.use("columns"))),
                tokens_push(library, builder.use("out"), "("),
                library.cell("ci", library.int_(0)),
                library.each(
                    builder.use("column_infos"),
                    "fi",
                    library.if_(
                        library.lt(library.int_(0), library.cv("ci")), tokens_push(library, builder.use("out"), ",")
                    ),
                    library.cset("ci", library.add(library.cv("ci"), library.int_(1))),
                    tokens_push_identifier(library, builder.use("out"), builder.field(builder.use("fi"), "sql_name")),
                ),
                tokens_push(library, builder.use("out"), ") values"),
                library.cell("ri", library.int_(0)),
                library.each(
                    builder.use("rows"),
                    "row",
                    builder.module_builder.labeled(
                        "rl",
                        builder.sequence(
                            builder.let("rii", library.cv("ri")),
                            library.cset("ri", library.add(library.cv("ri"), library.int_(1))),
                            library.if_(
                                library.lt(library.int_(0), builder.use("rii")),
                                tokens_push(library, builder.use("out"), ","),
                            ),
                            library.if_(
                                library.not_(
                                    library.eq(
                                        library.len_(builder.use("row")), library.len_(builder.use("column_infos"))
                                    )
                                ),
                                context_error(
                                    library,
                                    context,
                                    path,
                                    "Insert row ",
                                    library.to_s(builder.use("rii")),
                                    " has ",
                                    library.to_s(library.len_(builder.use("row"))),
                                    " values but ",
                                    library.to_s(library.len_(builder.use("column_infos"))),
                                    " columns were specified",
                                ),
                                builder.module_builder.return_label("rl"),
                            ),
                            tokens_push(library, builder.use("out"), "("),
                            library.range_(
                                library.len_(builder.use("row")),
                                "k",
                                library.if_(
                                    library.lt(library.int_(0), builder.use("k")),
                                    tokens_push(library, builder.use("out"), ","),
                                ),
                                builder.let("val", library.get(builder.use("row"), builder.use("k"))),
                                builder.let("fi", library.get(builder.use("column_infos"), builder.use("k"))),
                                builder.let(
                                    "vpath",
                                    path_push(
                                        library,
                                        path,
                                        "Insert row ",
                                        library.to_s(builder.use("rii")),
                                        " value ",
                                        library.to_s(builder.use("k")),
                                        " (",
                                        library.field_ref_debug(library.get(builder.use("columns"), builder.use("k"))),
                                        ")",
                                    ),
                                ),
                                builder.let(
                                    "vb",
                                    library.build(
                                        context, builder.use("vpath"), builder.use("scope"), builder.use("val")
                                    ),
                                ),
                                library.call(
                                    "check_assignable",
                                    builder.tuple(
                                        library.g(context, "errs"),
                                        builder.use("vpath"),
                                        builder.field(builder.use("fi"), "type"),
                                        builder.field(builder.use("vb"), "type"),
                                        library.some("expr", builder.use("val")),
                                    ),
                                ),
                                tokens_push(library, builder.use("out"), builder.field(builder.use("vb"), "sql")),
                            ),
                            tokens_push(library, builder.use("out"), ")"),
                        ),
                    ),
                ),
            ),
        ),
        builder.match_of(
            query_get("on_conflict"),
            "oc",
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
        library.ret(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def conflict_target(library, context, path, query_get, table_field):
    """`on conflict (<field>, ...)` of the conflict target fields (the let `cf`)."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), "on conflict"),
        library.if_(
            library.lt(library.int_(0), library.len_(builder.use("cf"))),
            tokens_push(library, builder.use("out"), "("),
            library.cell("ci", library.int_(0)),
            library.each(
                builder.use("cf"),
                "fr",
                library.if_(
                    library.lt(library.int_(0), library.cv("ci")), tokens_push(library, builder.use("out"), ",")
                ),
                library.cset("ci", library.add(library.cv("ci"), library.int_(1))),
                builder.match_of(
                    table_field(builder.use("fr")),
                    "fi",
                    None,
                    (
                        "some",
                        tokens_push_identifier(
                            library, builder.use("out"), builder.field(builder.use("fi"), "sql_name")
                        ),
                    ),
                    (
                        "none",
                        context_error(
                            library,
                            context,
                            path,
                            "Unknown field ",
                            library.field_ref_debug(builder.use("fr")),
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
    """`do update set ...` of the set pairs (the let `st`), `excluded` bound to the inserted row."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), "do update"),
        builder.let("set_scope", library.call("scope_clone", builder.use("scope"))),
        library.each(
            library.g(info, "fields"),
            "tf",
            library.call(
                "scope_put",
                builder.tuple(
                    builder.use("set_scope"),
                    library.mk(
                        "binding",
                        entry("id", builder.field(builder.use("tf"), "field_id")),
                        entry("table_id", library.s("excluded")),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.call_method(
            library.g(context, "table_aliases"), "put", builder.tuple(library.s("excluded"), query_get("table"))
        ),
        library.call(
            "set_build", builder.tuple(context, path, builder.use("set_scope"), builder.use("out"), builder.use("st"))
        ),
    ]


def query_head(library, query):
    """The query `query`'s errors (`errs`), context (`qc`), path (`qpath`) and built body (`res`)."""
    builder = library.builder
    return [
        builder.let("errs", library.call("errs_new")),
        builder.let(
            "qc",
            library.call(
                "query_context_new",
                builder.tuple(builder.use("errs"), library.call("version_tables_info", library.a(0))),
            ),
        ),
        builder.let("qpath", library.new_list("str", library.cat("Query ", builder.field(query, "name")))),
        builder.let(
            "res",
            library.call(
                "query_body_build",
                builder.tuple(
                    builder.field(query, "body"),
                    builder.use("qc"),
                    builder.use("qpath"),
                    builder.field(query, "res_count"),
                ),
            ),
        ),
    ]


def column_checks(library, errors_name):
    """The result column `rt` (index `ri`) named, its name unique unless the result is `single`, pushed to `returns`;
    `errors_name`: the let of the errors."""
    builder = library.builder
    return [
        builder.let("rname", builder.field(builder.use("rt"), "binding", "id")),
        library.if_(
            library.eq(builder.use("rname"), library.s("")),
            library.m(
                builder.use(errors_name),
                "err",
                builder.tuple(
                    builder.use("qpath"),
                    library.cat(
                        "Result element ",
                        library.to_s(builder.use("ri")),
                        " has no name; name it using `rename` if this is intentional",
                    ),
                ),
            ),
            builder.module_builder.return_label("rl"),
        ),
        library.if_(
            library.and_(
                library.not_(builder.use("single")),
                contains(
                    library, builder.use("returns"), lambda column: builder.field(column, "name"), builder.use("rname")
                ),
            ),
            library.m(
                builder.use(errors_name),
                "err",
                builder.tuple(
                    builder.use("qpath"),
                    library.cat(
                        "Result element ",
                        library.to_s(builder.use("ri")),
                        " has name ",
                        builder.use("rname"),
                        " which is already used by another result element; rename it using `as`",
                    ),
                ),
            ),
            builder.module_builder.return_label("rl"),
        ),
        library.push(
            builder.use("returns"),
            library.mk(
                "column", entry("name", builder.use("rname")), entry("type", builder.field(builder.use("rt"), "type"))
            ),
        ),
    ]


def query_errors(library, errors_name):
    """Return the errors (the let `errors_name`), if any."""
    builder = library.builder
    return library.if_(
        library.lt(library.int_(0), library.len_(library.g(builder.use(errors_name), "messages"))),
        library.ret(library.variant("query_res", "err", library.g(builder.use(errors_name), "messages"))),
    )


def returning_name(library, out, field_binding):
    """The let `name`: the binding of the returned `r` (its rename, written to `out` as `as <rename>`, or its field's,
    `field_binding()` over the field ref `fv`)."""
    builder = library.builder
    return builder.let(
        "name",
        library.match(
            builder.field(builder.use("r"), "rename"),
            "rn",
            [
                (
                    "some",
                    library.block_value(
                        tokens_push(library, out, "as"),
                        tokens_push_identifier(library, out, builder.use("rn")),
                        library.mk("binding", entry("id", builder.use("rn")), entry("table_id", library.s(""))),
                    ),
                ),
                (
                    "none",
                    library.match(
                        library.g(builder.field(builder.use("r"), "e"), "view"),
                        "fv",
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
                    library.lt(library.int_(0), library.len_(builder.use("fields"))),
                    report_error("Query has returning values but result count is None"),
                ),
            ),
        ],
        library.if_(
            library.eq(library.len_(builder.use("fields")), library.int_(0)),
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
    """The returned `r` (path `rpath`) built, checked scalar (`errors_of()` the errors; else leaving the label `ro`),
    written to `out` and pushed to `fields` (`field_binding` as in `returning_name`)."""
    builder = library.builder
    return [
        builder.let("rb", build(library, context, builder.use("rpath"), scope, builder.field(builder.use("r"), "e"))),
        builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(errors_of(), builder.use("rpath"), builder.field(builder.use("rb"), "type")),
            ),
            "t",
            None,
            ("none", builder.module_builder.return_label("ro")),
            (
                "some",
                builder.sequence(
                    tokens_push(library, out, builder.field(builder.use("rb"), "sql")),
                    returning_name(library, out, field_binding),
                    library.push(
                        builder.use("fields"),
                        library.mk(
                            "binding_type", entry("binding", builder.use("name")), entry("type", builder.use("t"))
                        ),
                    ),
                ),
            ),
        ),
    ]
