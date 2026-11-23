"""Shared query-part builders of the good-ormning ports (sqlite, pg, mariadb): the clause and query builders the
dialects' `query/*.rs` ports have in common, parameterized by the dialect where they differ."""

from functools import partial

from ..eco_mb import entry
from .common import contains, text, tokens_push_identifier, new_tokens, tokens_push
from .expr_common import build, built, empty_binding, empty_built, path_push


def context_error(library, c, pth, *msg):
    return library.context_error_in(c, pth, *msg)


def table_ref_debug(library, x):
    return library.cat("TableRef(", library.call("str_debug", x), ")")


def binding_of_ref(library, f):
    builder = library.builder
    return library.mk(
        "binding", entry("id", builder.field(f, "field_id")), entry("table_id", builder.field(f, "table_id"))
    )


def returning_values(library):
    builder = library.builder
    c, pth, scope, out, outputs, rc = [library.a(i) for i in range(6)]
    return [
        builder.let("fields", library.new_list("bt")),
        library.cell("i", library.int_(0)),
        library.each(
            outputs,
            "r",
            builder.module_builder.labeled(
                "ro",
                builder.sequence(
                    library.if_(library.lt(library.int_(0), library.cv("i")), tokens_push(library, out, ",")),
                    builder.let("rpath", path_push(library, pth, "Returning ", library.to_s(library.cv("i")))),
                    library.cset("i", library.add(library.cv("i"), library.int_(1))),
                    *returning_one(
                        library,
                        c,
                        scope,
                        out,
                        lambda: library.g(c, "errs"),
                        lambda: binding_of_ref(library, builder.use("fv")),
                    ),
                ),
            ),
        ),
        returning_count_check(library, rc, partial(context_error, library, c, pth)),
        library.ret(builder.use("fields")),
    ]


def lookup_table(library, c, table_id):
    builder = library.builder
    return builder.call_method(library.g(c, "tables"), "get", table_id)


def has_table(library, c, table_id):
    builder = library.builder
    return builder.call_method(library.g(c, "tables"), "has", table_id)


def field_info_of(library, c, f):
    """The field info of the field ref `f` in the context's tables, an option."""
    builder = library.builder
    return library.cond(
        has_table(library, c, builder.field(f, "table_id")),
        library.call(
            "table_info_field",
            builder.tuple(lookup_table(library, c, builder.field(f, "table_id")), builder.field(f, "field_id")),
        ),
        library.none("field_info"),
    )


def table_fields(library, info):
    builder = library.builder
    return library.block_value(
        builder.let("tfs", library.new_list("bt")),
        library.each(
            library.g(info, "fields"),
            "tf",
            library.push(
                builder.use("tfs"),
                library.mk(
                    "bt",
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


def aliased_scope(library, q, c):
    builder = library.builder
    return [
        builder.let("info", lookup_table(library, c, library.g(q, "get_table"))),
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
                                library.g(q, "get_alias"),
                                "al",
                                [("some", builder.use("al")), ("none", library.g(q, "get_table"))],
                            ),
                        ),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ),
        builder.match_of(
            library.g(q, "get_alias"),
            "al",
            builder.sequence(),
            (
                "some",
                builder.call_method(
                    library.g(c, "table_aliases"), "put", builder.tuple(builder.use("al"), library.g(q, "get_table"))
                ),
            ),
        ),
    ]


def extra_sources(library, q, c, pth, field, seg):
    builder = library.builder
    return [
        builder.let("extra_sqls", library.new_list("str")),
        library.cell("xi", library.int_(0)),
        library.each(
            library.g(q, "get_" + field),
            "xs",
            builder.let(
                "xb",
                library.call(
                    "named_source_build",
                    builder.tuple(c, path_push(library, pth, seg, library.to_s(library.cv("xi"))), builder.use("xs")),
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


def setter(library, obj, name, field, spec, wrap=None):
    builder, module_builder = library.builder, library.module_builder
    library.method(
        obj,
        name,
        spec,
        None,
        lambda: [module_builder.set(library.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def pusher(library, obj, name, field, spec, wrap=None):
    builder = library.builder
    library.method(
        obj,
        name,
        spec,
        None,
        lambda: [library.push(library.inner(field), wrap(builder.use("arg")) if wrap else builder.use("arg"))],
    )


def returning(library, x, rename):
    return library.mk("returning", entry("e", x), entry("rename", rename))


def returning_field(library, f):
    return returning(library, library.call("e_field", f), library.some("str", library.g(f, "id")))


def add_returns(library, obj, field="returning"):
    builder = library.builder
    pusher(library, obj, "return_", field, "expr", lambda x: returning(library, x, library.none("str")))
    pusher(library, obj, "return_field", field, "field", lambda f: returning_field(library, f))
    library.method(
        obj,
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
        obj,
        "return_named",
        ("tup", "str", "expr"),
        None,
        lambda: [
            library.push(library.inner(field), returning(library, library.a(1), library.some("str", library.a(0))))
        ],
    )
    library.method(
        obj,
        "returns",
        ("list", "returning"),
        None,
        lambda: [library.each(builder.use("arg"), "r", library.push(library.inner(field), builder.use("r")))],
    )


def field_refs(library, list_):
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
                contains(library, builder.use("seen"), lambda x: x, builder.use("fid")),
                library.panic("Duplicate field ", library.call("str_debug", builder.use("fid")), " in " + kind),
            ),
            library.push(builder.use("seen"), builder.use("fid")),
        ),
    ]


def build_query(library):
    builder = library.builder
    q = library.a(1)
    return [
        *query_head(library, q),
        builder.let("returns", library.new_list("column")),
        builder.let(
            "single",
            library.and_(
                library.eq(library.len_(builder.field(builder.use("res"), "type")), library.int_(1)),
                library.not_(library.is_some(builder.field(q, "res_name"))),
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
                    entry("name", builder.field(q, "name")),
                    entry("sql", builder.field(builder.use("res"), "sql")),
                    entry("args", library.g(builder.use("qc"), "args")),
                    entry("returns", builder.use("returns")),
                    entry("res_count", builder.field(q, "res_count")),
                    entry("res_name", builder.field(q, "res_name")),
                ),
            )
        ),
    ]


def new_defaulted(library, obj, src, fields):
    """`obj`'s constructor over `fields` ((name, default) pairs, in order): `"src"` is `src`, `"false"` false,
    `("list", spec)` an empty list, `("opt", spec)` none."""

    def value(d):
        if d == "src":
            return src
        if d == "false":
            return library.false()
        kind, spec = d
        return library.new_list(spec) if kind == "list" else library.none(spec)

    return library.new(obj, *[entry(n, value(d)) for n, d in fields])


def checked_boolean_clause(library, lets, out, c, pth, clause, seg, x, scope):
    """`<clause> <x>` when the optional `x` is set, `x` checked to be a bool; `lets`: the let names of `x`, its path and
    its build."""
    builder = library.builder
    x_name, path_name, built_name = lets
    return builder.match_of(
        x,
        x_name,
        builder.sequence(),
        (
            "some",
            builder.sequence(
                tokens_push(library, out, clause),
                builder.let(path_name, path_push(library, pth, seg)),
                builder.let(built_name, build(library, c, builder.use(path_name), scope, builder.use(x_name))),
                library.call(
                    "check_bool",
                    builder.tuple(c, builder.use(path_name), builder.field(builder.use(built_name), "type")),
                ),
                tokens_push(library, out, builder.field(builder.use(built_name), "sql")),
            ),
        ),
    )


def where_clause(library, out, c, pth, where, scope):
    return checked_boolean_clause(library, ("wh", "wpath", "wb"), out, c, pth, "where", "Where", where, scope)


def order_clause(library, out, c, pth, orders, scope, seg):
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
                    c,
                    path_push(library, pth, seg, library.to_s(library.cv("oi"))),
                    scope,
                    builder.field(builder.use("ob"), "expr"),
                ),
            ),
            library.cset("oi", library.add(library.cv("oi"), library.int_(1))),
            tokens_push(library, out, builder.field(builder.use("obb"), "sql")),
            tokens_push(library, out, library.call("order_sql", builder.field(builder.use("ob"), "order"))),
        ),
    )


def extra_sql_list(library, kw, counter):
    """`<kw> <sql>, ...` of the extra sources' SQL (the let `extra_sqls`) into `out`."""
    builder = library.builder
    return [
        tokens_push(library, builder.use("out"), kw),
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


def table_alias(library, q):
    """`as <alias>` of the statement `q`'s table into `out`."""
    builder = library.builder
    return builder.match_of(
        library.g(q, "get_alias"),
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


def returning_tail(library, q, c, pth, rc):
    """The statement `q`'s `returning` clause into `out`, and the built statement."""
    builder = library.builder
    return [
        builder.let(
            "out_type",
            library.call(
                "returning_build",
                builder.tuple(c, pth, builder.use("scope"), builder.use("out"), library.g(q, "get_returning"), rc),
            ),
        ),
        library.ret(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def update_build(library, after_table, where):
    """The crate's `Update::build`; `after_table(q)`: statements after the table (and alias), `where(out, c, pth,
    where_, scope)`: the `where` clause."""
    builder = library.builder
    q, c, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3)
    return [
        unknown_table(library, "update"),
        *aliased_scope(library, q, c),
        *extra_sources(library, q, c, pth, "from", "From "),
        builder.let("out", new_tokens(library)),
        tokens_push(library, builder.use("out"), "update"),
        tokens_push_identifier(library, builder.use("out"), library.g(builder.use("info"), "sql_name")),
        table_alias(library, q),
        *after_table(q),
        library.call(
            "set_build", builder.tuple(c, pth, builder.use("scope"), builder.use("out"), library.g(q, "get_values"))
        ),
        library.if_(
            library.lt(library.int_(0), library.len_(builder.use("extra_sqls"))), *extra_sql_list(library, "from", "fi")
        ),
        where(builder.use("out"), c, pth, library.g(q, "get_where_"), builder.use("scope")),
        *returning_tail(library, q, c, pth, rc),
    ]


def delete_build(library, after_table, using, where):
    """The crate's `Delete::build`; `after_table(q)` as in `update_build`, `using(c, pth)`: the statements when there
    are extra sources, `where` as in `update_build`."""
    builder = library.builder
    q, c, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3)
    return [
        unknown_table(library, "delete"),
        *aliased_scope(library, q, c),
        *extra_sources(library, q, c, pth, "using", "Using "),
        builder.let("out", new_tokens(library)),
        builder.match_of(
            library.g(q, "get_with"),
            "w",
            builder.sequence(),
            (
                "some",
                tokens_push(
                    library, builder.use("out"), library.call("with_build", builder.tuple(c, pth, builder.use("w")))
                ),
            ),
        ),
        tokens_push(library, builder.use("out"), "delete from"),
        tokens_push_identifier(library, builder.use("out"), library.g(builder.use("info"), "sql_name")),
        table_alias(library, q),
        *after_table(q),
        library.if_(library.lt(library.int_(0), library.len_(builder.use("extra_sqls"))), *using(c, pth)),
        where(builder.use("out"), c, pth, library.g(q, "get_where_"), builder.use("scope")),
        *returning_tail(library, q, c, pth, rc),
    ]


def insert_build(library, intro, conflict):
    """The crate's `Insert::build`; `intro(g)`: the statements up to the table name, `conflict(c, pth, g, info,
    tfield)`: the statements of a set `on_conflict` (the let `oc`)."""
    builder = library.builder
    q, c, pth, rc = library.a(0), library.a(1), library.a(2), library.a(3)

    def g(f):
        return library.g(q, "get_" + f)

    info = builder.use("info")

    def tfield(f):
        return library.call("table_info_field", builder.tuple(info, builder.field(f, "field_id")))

    def unknown_field(f):
        return context_error(
            library,
            c,
            pth,
            "Unknown field ",
            library.field_ref_debug(f),
            " for insert into ",
            table_ref_debug(library, g("table")),
        )

    return [
        unknown_table(library, "insert"),
        builder.let("info", lookup_table(library, c, g("table"))),
        builder.let("tkey", g("table")),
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
        *intro(g),
        tokens_push_identifier(library, builder.use("out"), library.g(info, "sql_name")),
        builder.let("columns", library.new_list("field_ref")),
        builder.let("rows", library.new_list(("list", "expr"))),
        builder.match_of(
            g("source"),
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
                            tfield(builder.use("sc")),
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
                                c,
                                path_push(library, pth, "Insert select"),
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
                                c,
                                pth,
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
                                            tfield(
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
                                            library.g(c, "errs"),
                                            pth,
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
            library.not_(library.is_tag(g("source"), ["select"])),
            builder.let("inserting", library.new_list("str")),
            builder.let("column_infos", library.new_list("field_info")),
            library.each(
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
                            library.push(builder.use("column_infos"), builder.use("fi")),
                            library.ifel(
                                contains(
                                    library,
                                    builder.use("inserting"),
                                    lambda x: x,
                                    builder.field(builder.use("col"), "field_id"),
                                ),
                                [
                                    context_error(
                                        library,
                                        c,
                                        pth,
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
                                lambda x: x,
                                builder.field(builder.use("tf"), "field_id"),
                            )
                        ),
                    ),
                    context_error(
                        library,
                        c,
                        pth,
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
                                    c,
                                    pth,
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
                                        pth,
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
                                    library.build(c, builder.use("vpath"), builder.use("scope"), builder.use("val")),
                                ),
                                library.call(
                                    "check_assignable",
                                    builder.tuple(
                                        library.g(c, "errs"),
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
            g("on_conflict"), "oc", builder.sequence(), ("some", builder.sequence(*conflict(c, pth, g, info, tfield)))
        ),
        builder.let(
            "out_type",
            library.call(
                "returning_build", builder.tuple(c, pth, builder.use("scope"), builder.use("out"), g("returning"), rc)
            ),
        ),
        library.ret(built(library, builder.use("out_type"), text(library, builder.use("out")))),
    ]


def conflict_target(library, c, pth, g, tfield):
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
                    tfield(builder.use("fr")),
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
                            c,
                            pth,
                            "Unknown field ",
                            library.field_ref_debug(builder.use("fr")),
                            " in conflict target for insert into ",
                            table_ref_debug(library, g("table")),
                        ),
                    ),
                ),
            ),
            tokens_push(library, builder.use("out"), ")"),
        ),
    ]


def conflict_update(library, c, pth, g, info):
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
        builder.call_method(library.g(c, "table_aliases"), "put", builder.tuple(library.s("excluded"), g("table"))),
        library.call(
            "set_build", builder.tuple(c, pth, builder.use("set_scope"), builder.use("out"), builder.use("st"))
        ),
    ]


def query_head(library, q):
    """The query `q`'s errors (`errs`), context (`qc`), path (`qpath`) and built body (`res`)."""
    builder = library.builder
    return [
        builder.let("errs", library.call("errs_new")),
        builder.let(
            "qc",
            library.call(
                "qctx_new", builder.tuple(builder.use("errs"), library.call("version_tables_info", library.a(0)))
            ),
        ),
        builder.let("qpath", library.new_list("str", library.cat("Query ", builder.field(q, "name")))),
        builder.let(
            "res",
            library.call(
                "query_body_build",
                builder.tuple(
                    builder.field(q, "body"), builder.use("qc"), builder.use("qpath"), builder.field(q, "res_count")
                ),
            ),
        ),
    ]


def column_checks(library, errs_name):
    """The result column `rt` (index `ri`) named, its name unique unless the result is `single`, pushed to `returns`;
    `errs_name`: the let of the errors."""
    builder = library.builder
    return [
        builder.let("rname", builder.field(builder.use("rt"), "binding", "id")),
        library.if_(
            library.eq(builder.use("rname"), library.s("")),
            library.m(
                builder.use(errs_name),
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
                contains(library, builder.use("returns"), lambda c: builder.field(c, "name"), builder.use("rname")),
            ),
            library.m(
                builder.use(errs_name),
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


def query_errors(library, errs_name):
    """Return the errors (the let `errs_name`), if any."""
    builder = library.builder
    return library.if_(
        library.lt(library.int_(0), library.len_(library.g(builder.use(errs_name), "messages"))),
        library.ret(library.variant("query_res", "err", library.g(builder.use(errs_name), "messages"))),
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


def returning_count_check(library, rc, cerr_):
    """The returned `fields` checked against the result count `rc` (`cerr_(*msg)` an error)."""
    builder = library.builder
    return library.match(
        rc,
        "_",
        [
            (
                "none",
                library.if_(
                    library.lt(library.int_(0), library.len_(builder.use("fields"))),
                    cerr_("Query has returning values but result count is None"),
                ),
            ),
        ],
        library.if_(
            library.eq(library.len_(builder.use("fields")), library.int_(0)),
            cerr_("Query has no returning values but result count is ", library.call("res_count_debug", rc)),
        ),
    )


def exports_schema(library, f, t, group, user_prims, table_extra):
    """`exports` entries: the schema object constructors; `table_extra()`: the dialect's extra `table` entries (after
    `field`)."""
    builder = library.builder
    return [
        entry(
            "table",
            builder.record(
                entry("type", t("table")),
                entry("field", f("table_field")),
                *table_extra(),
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
            builder.record(entry("type", t("constraint")), entry("renamed_from", f("constraint_renamed_from"))),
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
                entry("arr", f("type_arr")),
                *[entry(n, f("type_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_fields(library, f, t, group, user_prims):
    """`exports` entries: the field constructors."""
    builder = library.builder
    return [
        entry(
            "fields",
            builder.record(
                entry("type", t("field_type")),
                entry("opt", f("field_opt")),
                entry("migrate_fill", f("field_migrate_fill")),
                *[entry(n, f("field_" + n)) for n in user_prims],
            ),
        ),
    ]


def exports_frames(library, f, t, group):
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


def exports_select_body(library, f, t, group):
    """`exports` entries: the select body and shared statement constructors."""
    builder = library.builder
    return [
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
                    entry("build_query_named_res", f(kind + "_build_query_named_res")),
                    entry("build_migration", f(kind + "_build_migration")),
                    entry("body", f("body_" + kind)),
                ),
            )
            for kind in ["insert", "update", "delete"]
        ],
    ]


def exports_tail(library, f, t, group):
    """`exports` entries: the CTE, returning and migration constructors and the remaining types."""
    builder = library.builder
    return [
        entry("cte", builder.record(entry("type", t("cte")), entry("new", f("cte_new")))),
        entry("with", f("with_new")),
        entry("returning", f("returning")),
        entry("migrate", f("migrate")),
        entry("build_query", f("build_query")),
        entry("type_debug", f("type_debug")),
        entry("order_type", t("order")),
        entry("window_frame_type", t("window_frame")),
        entry("frame_bound_type", t("frame_bound")),
        entry("frame_exclude_type", t("frame_exclude")),
    ]


def exports_version(library, f, t, group):
    """`exports` entries: the version constructors."""
    builder = library.builder
    return [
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
    ]


def exports_ops(library, f, t, group, binops, orders, prefix_ops):
    """`exports` entries: the operator and order enums."""
    return [
        entry("binop", group("binop", [t_ for t_, _ in binops])),
        entry("prefix_op", group("prefix_op", [t_ for t_, _, _ in prefix_ops])),
        entry("order", group("order", [t_ for t_, _ in orders])),
    ]


def exports_results(library, f, t, group):
    """`exports` entries: the result types."""
    builder = library.builder
    return [
        entry("query_res", builder.record(entry("type", t("query_res")))),
        entry("migration_res", builder.record(entry("type", t("migration_res")))),
    ]


def returning_one(library, c, scope, out, errs_of, field_binding):
    """The returned `r` (path `rpath`) built, checked scalar (`errs_of()` the errors; else leaving the label `ro`),
    written to `out` and pushed to `fields` (`field_binding` as in `returning_name`)."""
    builder = library.builder
    return [
        builder.let("rb", build(library, c, builder.use("rpath"), scope, builder.field(builder.use("r"), "e"))),
        builder.match_of(
            library.call(
                "assert_scalar",
                builder.tuple(errs_of(), builder.use("rpath"), builder.field(builder.use("rb"), "type")),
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
                        library.mk("bt", entry("binding", builder.use("name")), entry("type", builder.use("t"))),
                    ),
                ),
            ),
        ),
    ]
