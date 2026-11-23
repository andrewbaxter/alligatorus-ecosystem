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
    library.obj("cte", [("body", "query_body"), ("columns", ("list", "cte_column")), ("table_id", "str")])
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
    library.obj(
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
            ("ignore", "bool"),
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
            ("join", ("list", "join")),
            ("limit", ("opt", "expr")),
            ("order", ("list", "order_by")),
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
        library.func(
            "res_count_" + tag, "()", "res_count", lambda tag=tag: [library.ret(library.variant("res_count", tag))]
        )
    library.func(
        "res_count_debug",
        "res_count",
        "str",
        lambda: [
            library.ret(library.match(builder.use("arg"), "_", [(tag, library.s(debug)) for tag, debug in RES_COUNTS]))
        ],
    )
    for tag in JOIN_TYPES:
        library.func(
            "join_type_" + tag, "()", "join_type", lambda tag=tag: [library.ret(library.variant("join_type", tag))]
        )
    for tag, _ in JUNCTIONS:
        library.func(
            "junction_op_" + tag,
            "()",
            "junction_op",
            lambda tag=tag: [library.ret(library.variant("junction_op", tag))],
        )
    for tag, _ in LOCKS:
        library.func(
            "select_lock_" + tag,
            "()",
            "select_lock",
            lambda tag=tag: [library.ret(library.variant("select_lock", tag))],
        )
    library.func(
        "insert_conflict_replace",
        "()",
        "insert_conflict",
        lambda: [library.ret(library.variant("insert_conflict", "replace"))],
    )

    declare_clauses(library)
    declare_select(library)
    declare_statements(library)
    declare_builders(library)
    declare_generate(library)


# ---- shorthands


def field_ref_debug(library, field_reference):
    return library.cat(
        "FieldRef { field_id: ",
        mariadb_expr.quoted(library, library.builder.field(field_reference, "field_id")),
        ", table_id: ",
        mariadb_expr.quoted(library, library.builder.field(field_reference, "table_id")),
        " }",
    )


def make_binding(library, id_, table_id):
    return library.mk("binding", entry("id", id_), entry("table_id", table_id))


def binding_key(library, binding):
    return library.cat(library.builder.field(binding, "table_id"), SEPARATOR, library.builder.field(binding, "id"))


def build(library, context, path, scope, expr):
    return library.call("expr_build", library.builder.tuple(context, path, scope, expr))


def has_table(library, context, table_id):
    return library.builder.call_method(library.g(context, "tables"), "has", table_id)


def lookup_table(library, context, table_id):
    return library.builder.call_method(library.g(context, "tables"), "get", table_id)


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
        library.cell(name + "_i", library.int_(0)),
        library.each(
            list_,
            element_name,
            builder.let(name, library.cv(name + "_i")),
            library.cset(name + "_i", library.add(library.cv(name + "_i"), library.int_(1))),
            *statements,
        ),
    )


def comma(library, out, i):
    return library.if_(library.lt(library.int_(0), i), tokens_push(library, out, ","))


def order_clause(library, out, context, path, orders, scope):
    builder = library.builder
    return library.if_(
        library.lt(library.int_(0), library.len_(orders)),
        tokens_push(library, out, "order by"),
        counted(
            library,
            "oi",
            orders,
            "ob",
            builder.let("opath", path_push(library, path, "Order by clause ", library.to_s(builder.use("oi")))),
            comma(library, out, builder.use("oi")),
            builder.let(
                "obb", build(library, context, builder.use("opath"), scope, builder.field(builder.use("ob"), "expr"))
            ),
            tokens_push(library, out, builder.field(builder.use("obb"), "sql")),
            tokens_push(library, out, library.call("order_sql", builder.field(builder.use("ob"), "order"))),
        ),
    )


def group_scope(library, scope, out_type):
    """`scope` plus the outputs (by their local name) whose name no scope key has."""
    builder = library.builder
    return [
        builder.let("group_scope", library.call("scope_clone", scope)),
        library.each(
            out_type,
            "gt",
            library.if_(
                library.and_(
                    library.not_(library.eq(builder.field(builder.use("gt"), "binding", "id"), library.s(""))),
                    library.not_(
                        contains(
                            library,
                            library.g(scope, "entries"),
                            lambda binding_type: builder.field(binding_type, "binding", "id"),
                            builder.field(builder.use("gt"), "binding", "id"),
                        )
                    ),
                ),
                put(
                    library,
                    builder.use("group_scope"),
                    make_binding(library, builder.field(builder.use("gt"), "binding", "id"), library.s("")),
                    builder.field(builder.use("gt"), "type"),
                ),
            ),
        ),
    ]


def group_having(library, out, context, path, group, having):
    builder = library.builder
    return builder.sequence(
        library.if_(
            library.lt(library.int_(0), library.len_(group)),
            tokens_push(library, out, "group by"),
            counted(
                library,
                "gi",
                group,
                "gx",
                builder.let("gpath", path_push(library, path, "Group by clause ", library.to_s(builder.use("gi")))),
                comma(library, out, builder.use("gi")),
                builder.let(
                    "gb", build(library, context, builder.use("gpath"), builder.use("group_scope"), builder.use("gx"))
                ),
                tokens_push(library, out, builder.field(builder.use("gb"), "sql")),
            ),
        ),
        builder.match_of(
            having,
            "hv",
            builder.sequence(),
            (
                "some",
                builder.sequence(
                    tokens_push(library, out, "having"),
                    builder.let("hpath", path_push(library, path, "Having")),
                    builder.let(
                        "hb",
                        build(library, context, builder.use("hpath"), builder.use("group_scope"), builder.use("hv")),
                    ),
                    library.call(
                        "check_bool",
                        builder.tuple(context, builder.use("hpath"), builder.field(builder.use("hb"), "type")),
                    ),
                    tokens_push(library, out, builder.field(builder.use("hb"), "sql")),
                ),
            ),
        ),
    )


def junctions_clause(library, out, context, path, junctions):
    """The junctions, each checked against (and refining) the cell `ot`."""
    builder = library.builder
    return counted(
        library,
        "jni",
        junctions,
        "jn",
        builder.let("jnpath", path_push(library, path, "Junction ", library.to_s(builder.use("jni")))),
        tokens_push(
            library,
            out,
            library.match(
                builder.field(builder.use("jn"), "op"), "_", [(tag, library.s(sql)) for tag, sql in JUNCTIONS]
            ),
        ),
        builder.let(
            "jnb",
            library.call(
                "query_body_build",
                builder.tuple(
                    builder.field(builder.use("jn"), "body"),
                    context,
                    builder.use("jnpath"),
                    library.variant("res_count", "many"),
                ),
            ),
        ),
        library.cset(
            "ot",
            library.call(
                "check_general_same",
                builder.tuple(
                    context, builder.use("jnpath"), library.cv("ot"), builder.field(builder.use("jnb"), "type")
                ),
            ),
        ),
        tokens_push(library, out, "("),
        tokens_push(library, out, builder.field(builder.use("jnb"), "sql")),
        tokens_push(library, out, ")"),
    )


# ---- utils.rs


def declare_clauses(library):
    builder = library.builder
    context, path = library.a(0), library.a(1)

    def returning_values():
        context, path, scope, out, outputs, result_count = [library.a(i) for i in range(6)]
        return [
            builder.let("fields", library.new_list("binding_type")),
            counted(
                library,
                "ri",
                outputs,
                "r",
                builder.module_builder.labeled(
                    "ro",
                    builder.sequence(
                        comma(library, out, builder.use("ri")),
                        builder.let("rpath", path_push(library, path, "Returning ", library.to_s(builder.use("ri")))),
                        *returning_one(
                            library,
                            context,
                            scope,
                            out,
                            lambda: library.m(context, "errs"),
                            lambda: make_binding(
                                library,
                                builder.field(builder.use("fv"), "field_id"),
                                builder.field(builder.use("fv"), "table_id"),
                            ),
                        ),
                    ),
                ),
            ),
            returning_count_check(library, result_count, partial(context_error, library, context, path)),
            library.ret(builder.use("fields")),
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
    library.func("returning_values_build", returning_values_arguments, ("list", "binding_type"), returning_values)
    library.func(
        "returning_build",
        returning_values_arguments,
        ("list", "binding_type"),
        lambda: [
            library.if_(
                library.lt(library.int_(0), library.len_(library.a(4))), tokens_push(library, library.a(3), "returning")
            ),
            library.ret(library.call("returning_values_build", builder.tuple(*[library.a(i) for i in range(6)]))),
        ],
    )

    # the field of the table `key` (its info `info`) a field ref names (the crate's `fields.get(&field_ref)`)
    library.func(
        "table_field_of",
        ("tup", "str", "table_info", "field_ref"),
        ("opt", "field_info"),
        lambda: [
            library.ret(
                library.cond(
                    library.eq(builder.field(library.a(2), "table_id"), library.a(0)),
                    library.call(
                        "table_info_field", builder.tuple(library.a(1), builder.field(library.a(2), "field_id"))
                    ),
                    library.none("field_info"),
                )
            )
        ],
    )

    def set_build():
        context, path, scope, out, values, qualify = [library.a(i) for i in range(6)]
        return [
            counted(
                library,
                "si",
                values,
                "sp",
                builder.module_builder.labeled(
                    "sl",
                    builder.sequence(
                        builder.let("spath", path_push(library, path, "Set field ", library.to_s(builder.use("si")))),
                        comma(library, out, builder.use("si")),
                        builder.let("sf", builder.field(builder.use("sp"), "field")),
                        builder.let(
                            "alias_some",
                            builder.call_method(
                                library.g(context, "table_aliases"), "has", builder.field(builder.use("sf"), "table_id")
                            ),
                        ),
                        builder.let(
                            "tref",
                            library.cond(
                                builder.use("alias_some"),
                                builder.call_method(
                                    library.g(context, "table_aliases"),
                                    "get",
                                    builder.field(builder.use("sf"), "table_id"),
                                ),
                                builder.field(builder.use("sf"), "table_id"),
                            ),
                        ),
                        library.if_(
                            library.not_(has_table(library, context, builder.use("tref"))),
                            context_error(
                                library,
                                context,
                                builder.use("spath"),
                                "Set field ",
                                field_ref_debug(library, builder.use("sf")),
                                " is in an unknown table",
                            ),
                            builder.module_builder.return_label("sl"),
                        ),
                        builder.let("tinfo", lookup_table(library, context, builder.use("tref"))),
                        builder.match_of(
                            library.call(
                                "table_info_field",
                                builder.tuple(builder.use("tinfo"), builder.field(builder.use("sf"), "field_id")),
                            ),
                            "fi",
                            None,
                            (
                                "none",
                                context_error(
                                    library,
                                    context,
                                    builder.use("spath"),
                                    "Set field ",
                                    field_ref_debug(library, builder.use("sf")),
                                    " is not known",
                                ),
                            ),
                            (
                                "some",
                                builder.sequence(
                                    library.if_(
                                        qualify,
                                        library.ifel(
                                            builder.use("alias_some"),
                                            [
                                                tokens_push_identifier(
                                                    library, out, builder.field(builder.use("sf"), "table_id")
                                                )
                                            ],
                                            [
                                                tokens_push_identifier(
                                                    library, out, library.g(builder.use("tinfo"), "sql_name")
                                                )
                                            ],
                                        ),
                                        tokens_push(library, out, "."),
                                    ),
                                    tokens_push_identifier(library, out, builder.field(builder.use("fi"), "sql_name")),
                                    tokens_push(library, out, "="),
                                    builder.let(
                                        "vb",
                                        build(
                                            library,
                                            context,
                                            builder.use("spath"),
                                            scope,
                                            builder.field(builder.use("sp"), "value"),
                                        ),
                                    ),
                                    library.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            library.m(context, "errs"),
                                            builder.use("spath"),
                                            builder.field(builder.use("fi"), "type"),
                                            builder.field(builder.use("vb"), "type"),
                                            library.some("expr", builder.field(builder.use("sp"), "value")),
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("vb"), "sql")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    library.func(
        "set_build",
        ("tup", "query_context", ("list", "str"), "scope", "tokens", ("list", "set_pair"), "bool"),
        None,
        set_build,
    )

    def order_limit_build():
        context, path, scope, out, orders, limit = [library.a(i) for i in range(6)]
        return [
            order_clause(library, out, context, path, orders, scope),
            builder.match_of(
                limit,
                "lim",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        library.call("check_limit_arg", builder.tuple(context, path, builder.use("lim"))),
                        tokens_push(library, out, "limit"),
                        builder.let("lpath", path_push(library, path, "Limit")),
                        builder.let("lb", build(library, context, builder.use("lpath"), scope, builder.use("lim"))),
                        library.call(
                            "check_limit_type",
                            builder.tuple(context, builder.use("lpath"), builder.field(builder.use("lb"), "type")),
                        ),
                        tokens_push(library, out, builder.field(builder.use("lb"), "sql")),
                    ),
                ),
            ),
        ]

    library.func(
        "order_limit_build",
        ("tup", "query_context", ("list", "str"), "scope", "tokens", ("list", "order_by"), ("opt", "expr")),
        None,
        order_limit_build,
    )

    def cte_field(column, type_):
        return library.mk(
            "field_info",
            entry("field_id", builder.field(column, "field_id")),
            entry("has_default", library.false()),
            entry("sql_name", builder.field(column, "sql_name")),
            entry("type", type_),
        )

    def got_type(binding_types, index):
        return builder.field(library.get(builder.field(binding_types, "type"), index), "type")

    def with_build():
        with_ = library.a(2)
        return [
            builder.let("out", new_tokens(library)),
            tokens_push(library, builder.use("out"), "with"),
            library.if_(builder.field(with_, "recursive"), tokens_push(library, builder.use("out"), "recursive")),
            counted(
                library,
                "ci",
                builder.field(with_, "ctes"),
                "cte",
                comma(library, builder.use("out"), builder.use("ci")),
                builder.let("cpath", path_push(library, path, "CTE ", library.to_s(builder.use("ci")))),
                builder.let("cols", library.g(builder.use("cte"), "columns")),
                builder.let("ctid", library.g(builder.use("cte"), "table_id")),
                tokens_push_identifier(library, builder.use("out"), builder.use("ctid")),
                tokens_push(library, builder.use("out"), "("),
                counted(
                    library,
                    "coli",
                    builder.use("cols"),
                    "col",
                    comma(library, builder.use("out"), builder.use("coli")),
                    tokens_push_identifier(library, builder.use("out"), builder.field(builder.use("col"), "sql_name")),
                ),
                tokens_push(library, builder.use("out"), ")"),
                tokens_push(library, builder.use("out"), "as"),
                tokens_push(library, builder.use("out"), "("),
                library.if_(
                    builder.field(with_, "recursive"),
                    builder.let("real_errs", library.m(context, "errs")),
                    library.m(context, "set_errs", library.call("errs_new")),
                    builder.let(
                        "first",
                        library.call(
                            "query_body_build",
                            builder.tuple(
                                library.g(builder.use("cte"), "body"),
                                context,
                                builder.use("cpath"),
                                library.variant("res_count", "many"),
                            ),
                        ),
                    ),
                    library.m(context, "set_errs", builder.use("real_errs")),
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
                                    builder.use("rfields"), cte_field(builder.use("col"), builder.use("want"))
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
                                        cte_field(builder.use("col"), got_type(builder.use("first"), builder.use("k"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        library.g(context, "tables"),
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
                            context,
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
                        context,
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
                        "constraint_type",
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
                                                "check_assignable_expr",
                                                builder.tuple(
                                                    library.m(context, "errs"),
                                                    path_push(
                                                        library,
                                                        builder.use("cpath"),
                                                        "Select return ",
                                                        library.to_s(builder.use("k")),
                                                    ),
                                                    builder.use("want"),
                                                    one_binding_type(
                                                        library, got_type(builder.use("bb"), builder.use("k"))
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
                                        library.some("type", got_type(builder.use("bb"), builder.use("k"))),
                                        library.none("type"),
                                    ),
                                ),
                            ],
                        ),
                    ),
                    builder.match_of(
                        builder.use("constraint_type"),
                        "ct2",
                        None,
                        ("none", builder.sequence()),
                        (
                            "some",
                            library.push(builder.use("fields"), cte_field(builder.use("col"), builder.use("ct2"))),
                        ),
                    ),
                ),
                builder.call_method(
                    library.g(context, "tables"),
                    "put",
                    builder.tuple(
                        builder.use("ctid"),
                        library.new(
                            "table_info", entry("sql_name", builder.use("ctid")), entry("fields", builder.use("fields"))
                        ),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("bb"), "sql")),
                tokens_push(library, builder.use("out"), ")"),
            ),
            library.ret(text(library, builder.use("out"))),
        ]

    library.func("with_build", ("tup", "query_context", ("list", "str"), "with"), "str", with_build)

    # every scope entry made optional (a right join)
    library.func(
        "scope_option_all",
        "scope",
        None,
        lambda: [
            builder.let("ents", library.g(builder.use("arg"), "entries")),
            library.range_(
                library.len_(builder.use("ents")),
                "k",
                builder.let("ent", library.get(builder.use("ents"), builder.use("k"))),
                library.list_set(
                    builder.use("ents"),
                    builder.use("k"),
                    library.mk(
                        "binding_type",
                        entry("binding", builder.field(builder.use("ent"), "binding")),
                        entry(
                            "type",
                            mariadb_expr.with_optional(
                                library, builder.field(builder.use("ent"), "type"), library.true()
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
        return library.mk(
            "binding_type",
            entry("binding", builder.field(binding_type, "binding")),
            entry("type", mariadb_expr.with_optional(library, builder.field(binding_type, "type"), library.true())),
        )

    def build_joins():
        context, path, joins, scope = library.a(0), library.a(1), library.a(2), library.a(3)
        condition = builder.field(builder.use("je"), "condition")
        join_type = builder.field(builder.use("je"), "type")
        source_types = builder.field(builder.use("src"), "type")

        def visible_left(name):
            """The first scope key named `name` of a table, not hidden."""
            return first_where(
                library,
                library.g(scope, "entries"),
                "lk",
                library.and_(
                    library.eq(builder.field(builder.use("lk"), "binding", "id"), name),
                    library.not_(library.eq(builder.field(builder.use("lk"), "binding", "table_id"), library.s(""))),
                    library.not_(
                        contains(
                            library,
                            builder.use("hidden"),
                            lambda element: element,
                            binding_key(library, builder.field(builder.use("lk"), "binding")),
                        )
                    ),
                ),
                builder.field(builder.use("lk"), "binding"),
                "binding",
            )

        def merged(column, left, right):
            return library.push(
                builder.use("merged"),
                library.mk("merged_col", entry("col", column), entry("left", left), entry("right", right)),
            )

        return [
            builder.let("out", new_tokens(library)),
            builder.let("hidden", library.new_list("str")),
            counted(
                library,
                "ji",
                joins,
                "je",
                builder.let("jpath", path_push(library, path, "Join ", library.to_s(builder.use("ji")))),
                builder.let(
                    "natural",
                    library.match(
                        condition, "jc", [("some", library.is_tag(builder.use("jc"), ["natural"]))], library.false()
                    ),
                ),
                library.if_(
                    library.is_tag(join_type, ["comma"]),
                    library.each(
                        library.g(scope, "entries"),
                        "hk",
                        library.push(
                            builder.use("hidden"), binding_key(library, builder.field(builder.use("hk"), "binding"))
                        ),
                    ),
                ),
                library.if_(
                    builder.use("natural"),
                    library.if_(
                        library.is_tag(join_type, ["comma", "cross"]),
                        context_error(
                            library, context, builder.use("jpath"), "Natural joins can't be comma or cross joins"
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
                            ("comma", library.s(",")),
                            ("inner", library.cond(builder.use("natural"), library.s("join"), library.s("inner join"))),
                            ("left", library.s("left join")),
                            ("right", library.s("right join")),
                            ("cross", library.s("cross join")),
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
                        builder.use("jpath"),
                        "MariaDB requires `on` or `using` for left and right joins",
                    ),
                ),
                builder.let(
                    "src",
                    library.call(
                        "named_source_build",
                        builder.tuple(context, builder.use("jpath"), builder.field(builder.use("je"), "source")),
                    ),
                ),
                tokens_push(library, builder.use("out"), builder.field(builder.use("src"), "sql")),
                builder.let("merged", library.new_list("merged_col")),
                builder.match_of(
                    condition,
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
                                library.each(
                                    builder.use("jcv"),
                                    "col",
                                    builder.let("left", visible_left(builder.use("col"))),
                                    builder.let(
                                        "right",
                                        first_where(
                                            library,
                                            source_types,
                                            "rk",
                                            library.eq(
                                                builder.field(builder.use("rk"), "binding", "id"), builder.use("col")
                                            ),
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
                                            context_error(
                                                library,
                                                context,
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
                                                    context_error(
                                                        library,
                                                        context,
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
                                library.each(
                                    source_types,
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
                    join_type,
                    "_",
                    None,
                    *[
                        (
                            kind,
                            library.each(
                                source_types,
                                "nf",
                                put(
                                    library,
                                    scope,
                                    builder.field(builder.use("nf"), "binding"),
                                    builder.field(builder.use("nf"), "type"),
                                ),
                            ),
                        )
                        for kind in ["comma", "inner", "cross"]
                    ],
                    (
                        "left",
                        library.each(
                            source_types,
                            "nf",
                            put(
                                library,
                                scope,
                                builder.field(builder.use("nf"), "binding"),
                                builder.field(optional_binding_type(builder.use("nf")), "type"),
                            ),
                        ),
                    ),
                    (
                        "right",
                        builder.sequence(
                            library.call("scope_option_all", scope),
                            library.each(
                                source_types,
                                "nf",
                                put(
                                    library,
                                    scope,
                                    builder.field(builder.use("nf"), "binding"),
                                    builder.field(builder.use("nf"), "type"),
                                ),
                            ),
                        ),
                    ),
                ),
                library.each(
                    builder.use("merged"),
                    "mc",
                    builder.match_of(
                        library.call(
                            "scope_get",
                            builder.tuple(
                                scope,
                                library.cond(
                                    library.is_tag(join_type, ["right"]),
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
                                library,
                                scope,
                                make_binding(library, builder.field(builder.use("mc"), "col"), library.s("")),
                                builder.use("mt"),
                            ),
                        ),
                    ),
                ),
                builder.match_of(
                    condition,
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
                                    tokens_push(library, builder.use("out"), "on"),
                                    builder.let("on_scope", library.call("scope_new")),
                                    library.each(
                                        library.g(scope, "entries"),
                                        "ok",
                                        library.if_(
                                            library.not_(
                                                contains(
                                                    library,
                                                    builder.use("hidden"),
                                                    lambda element: element,
                                                    binding_key(library, builder.field(builder.use("ok"), "binding")),
                                                )
                                            ),
                                            put(
                                                library,
                                                builder.use("on_scope"),
                                                builder.field(builder.use("ok"), "binding"),
                                                builder.field(builder.use("ok"), "type"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "onb",
                                        build(
                                            library,
                                            context,
                                            path_push(library, builder.use("jpath"), "On"),
                                            builder.use("on_scope"),
                                            builder.use("jcv"),
                                        ),
                                    ),
                                    library.call(
                                        "check_bool",
                                        builder.tuple(
                                            context, builder.use("jpath"), builder.field(builder.use("onb"), "type")
                                        ),
                                    ),
                                    tokens_push(library, builder.use("out"), builder.field(builder.use("onb"), "sql")),
                                ),
                            ),
                            (
                                "using",
                                builder.sequence(
                                    tokens_push(library, builder.use("out"), "using ("),
                                    counted(
                                        library,
                                        "ui",
                                        builder.use("jcv"),
                                        "uc",
                                        comma(library, builder.use("out"), builder.use("ui")),
                                        tokens_push_identifier(library, builder.use("out"), builder.use("uc")),
                                    ),
                                    tokens_push(library, builder.use("out"), ")"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(text(library, builder.use("out"))),
        ]

    library.func(
        "joins_build", ("tup", "query_context", ("list", "str"), ("list", "join"), "scope"), "str", build_joins
    )

    def unnest_case():
        context, path = library.a(0), library.a(1)
        json_source = builder.use("js")
        return library.block_value(
            builder.let("upath", path_push(library, path, "Unnest (", builder.field(json_source, "param"), ")")),
            builder.match_of(
                builder.field(library.a(2), "alias"),
                "ual",
                None,
                (
                    "none",
                    builder.sequence(
                        context_error(
                            library, context, builder.use("upath"), "MariaDB requires derived tables to have an alias"
                        ),
                        library.ret(empty_built(library)),
                    ),
                ),
                ("some", builder.sequence()),
            ),
            builder.let("ualias", library.unwrap(builder.field(library.a(2), "alias"), "unnest alias")),
            library.if_(
                library.not_(
                    library.call(
                        "list_param_values",
                        builder.tuple(
                            context,
                            builder.use("upath"),
                            builder.field(json_source, "param"),
                            builder.field(json_source, "types"),
                        ),
                    )
                ),
                library.ret(empty_built(library)),
            ),
            builder.let("utypes", library.new_list("type")),
            library.each(
                builder.field(json_source, "types"), "ut", library.push(builder.use("utypes"), builder.use("ut"))
            ),
            builder.let("names", library.new_list("str")),
            library.ifel(
                library.eq(library.len_(builder.use("utypes")), library.int_(1)),
                [library.push(builder.use("names"), builder.use("ualias"))],
                [
                    library.range_(
                        library.len_(builder.use("utypes")),
                        "k",
                        library.push(builder.use("names"), library.s("unnest")),
                    )
                ],
            ),
            library.if_(
                builder.field(json_source, "with_ordinality"),
                library.push(builder.use("utypes"), simple(library, "i64")),
                library.push(builder.use("names"), library.s("ordinality")),
            ),
            library.if_(
                library.lt(library.len_(builder.use("names")), library.len_(builder.field(json_source, "columns"))),
                context_error(
                    library,
                    context,
                    builder.use("upath"),
                    "unnest has ",
                    library.to_s(library.len_(builder.use("names"))),
                    " columns but ",
                    library.to_s(library.len_(builder.field(json_source, "columns"))),
                    " aliases were given",
                ),
            ),
            library.range_(
                library.len_(builder.use("names")),
                "k",
                library.if_(
                    library.lt(builder.use("k"), library.len_(builder.field(json_source, "columns"))),
                    library.list_set(
                        builder.use("names"),
                        builder.use("k"),
                        library.get(builder.field(json_source, "columns"), builder.use("k")),
                    ),
                ),
            ),
            builder.let("seen", library.new_list("str")),
            library.each(
                builder.use("names"),
                "n",
                library.ifel(
                    contains(library, builder.use("seen"), lambda element: element, builder.use("n")),
                    [
                        context_error(
                            library,
                            context,
                            builder.use("upath"),
                            "unnest has multiple columns named ",
                            mariadb_expr.quoted(library, builder.use("n")),
                            ", give them column aliases",
                        )
                    ],
                    [library.push(builder.use("seen"), builder.use("n"))],
                ),
            ),
            builder.let(
                "qi",
                library.m(
                    context,
                    "push_query_arg",
                    library.variant(
                        "query_arg",
                        "table",
                        library.mk(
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
            tokens_push(library, builder.use("out"), library.cat(MARKER, "T", library.to_s(builder.use("qi")), MARKER)),
            builder.let("ufields", library.new_list("binding_type")),
            library.range_(
                library.len_(builder.use("names")),
                "k",
                library.push(
                    builder.use("ufields"),
                    library.mk(
                        "binding_type",
                        entry(
                            "binding",
                            make_binding(library, library.get(builder.use("names"), builder.use("k")), library.s("")),
                        ),
                        entry("type", library.get(builder.use("utypes"), builder.use("k"))),
                    ),
                ),
            ),
            builder.use("ufields"),
        )

    def named_source_build():
        context, path, source = library.a(0), library.a(1), library.a(2)
        return [
            builder.let("out", new_tokens(library)),
            builder.let(
                "tkey",
                library.match(builder.field(source, "source"), "tk", [("table", builder.use("tk"))], library.s("")),
            ),
            builder.let(
                "fields",
                library.match(
                    builder.field(source, "source"),
                    "js",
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
                                    "sb",
                                    library.call(
                                        "select_build",
                                        builder.tuple(
                                            builder.use("js"),
                                            context,
                                            path_push(library, path, "From subselect"),
                                            library.variant("res_count", "many"),
                                        ),
                                    ),
                                ),
                                tokens_push(library, builder.use("out"), "("),
                                tokens_push(library, builder.use("out"), builder.field(builder.use("sb"), "sql")),
                                tokens_push(library, builder.use("out"), ")"),
                                builder.field(builder.use("sb"), "type"),
                            ),
                        ),
                        (
                            "table",
                            library.block_value(
                                library.if_(
                                    library.not_(has_table(library, context, builder.use("js"))),
                                    context_error(
                                        library,
                                        context,
                                        path_push(library, path, "From"),
                                        "No table with id ",
                                        table_ref_debug(library, builder.use("js")),
                                        " in version",
                                    ),
                                    library.ret(empty_built(library)),
                                ),
                                builder.let("info", lookup_table(library, context, builder.use("js"))),
                                tokens_push_identifier(
                                    library, builder.use("out"), library.g(builder.use("info"), "sql_name")
                                ),
                                builder.let("tfs", library.new_list("binding_type")),
                                library.each(
                                    library.g(builder.use("info"), "fields"),
                                    "tf",
                                    library.push(
                                        builder.use("tfs"),
                                        library.mk(
                                            "binding_type",
                                            entry(
                                                "binding",
                                                make_binding(
                                                    library,
                                                    builder.field(builder.use("tf"), "field_id"),
                                                    builder.use("js"),
                                                ),
                                            ),
                                            entry("type", builder.field(builder.use("tf"), "type")),
                                        ),
                                    ),
                                ),
                                builder.use("tfs"),
                            ),
                        ),
                        ("empty", library.new_list("binding_type")),
                        ("unnest", unnest_case()),
                    ],
                ),
            ),
            builder.match_of(
                builder.field(source, "alias"),
                "al",
                None,
                ("none", library.ret(built(library, builder.use("fields"), text(library, builder.use("out"))))),
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, builder.use("out"), "as"),
                        tokens_push_identifier(library, builder.use("out"), builder.use("al")),
                        library.if_(
                            library.is_tag(builder.field(source, "source"), ["table"]),
                            builder.call_method(
                                library.g(context, "table_aliases"),
                                "put",
                                builder.tuple(builder.use("al"), builder.use("tkey")),
                            ),
                        ),
                        builder.let("aliased", library.new_list("binding_type")),
                        library.each(
                            builder.use("fields"),
                            "af",
                            library.push(
                                builder.use("aliased"),
                                library.mk(
                                    "binding_type",
                                    entry(
                                        "binding",
                                        make_binding(
                                            library,
                                            builder.field(builder.use("af"), "binding", "id"),
                                            builder.use("al"),
                                        ),
                                    ),
                                    entry("type", builder.field(builder.use("af"), "type")),
                                ),
                            ),
                        ),
                        library.ret(built(library, builder.use("aliased"), text(library, builder.use("out")))),
                    ),
                ),
            ),
        ]

    library.func(
        "named_source_build", ("tup", "query_context", ("list", "str"), "named_source"), "built", named_source_build
    )

    def limit_offset(query, context, path, out, scope, getter, select):
        """`limit`/`offset`: the select checks the limit type, the select body compares with i64."""
        statements = []
        for clause, label in [("limit", "limit" if select else "Limit"), ("offset", "offset" if select else "Offset")]:
            if select:
                check = library.call(
                    "check_limit_type",
                    builder.tuple(context, builder.use("lpath"), builder.field(builder.use("lb"), "type")),
                )
            else:
                check = library.drop(
                    library.call(
                        "check_general_same",
                        builder.tuple(
                            context,
                            builder.use("lpath"),
                            builder.field(builder.use("lb"), "type"),
                            one_binding_type(library, simple(library, "i64")),
                        ),
                    )
                )
            statements.append(
                builder.match_of(
                    getter(clause),
                    "lo",
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            library.call("check_limit_arg", builder.tuple(context, path, builder.use("lo"))),
                            tokens_push(library, out, clause),
                            builder.let("lpath", path_push(library, path, label)),
                            builder.let("lb", build(library, context, builder.use("lpath"), scope, builder.use("lo"))),
                            check,
                            tokens_push(library, out, builder.field(builder.use("lb"), "sql")),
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
        query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)

        def getter(field):
            return library.g(query, "get_" + field)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let(
                "with_text",
                library.match(
                    getter("with"),
                    "w",
                    [
                        (
                            "some",
                            library.some(
                                "str", library.call("with_build", builder.tuple(context, path, builder.use("w")))
                            ),
                        )
                    ],
                    library.none("str"),
                ),
            ),
            builder.let("out", new_tokens(library)),
            builder.let("scope", library.call("scope_new")),
            library.cell("ot", library.new_list("binding_type")),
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
                                library.lt(library.int_(0), library.len_(getter("returning"))),
                            ),
                            context_error(
                                library,
                                context,
                                path,
                                "A select with a first query can't have its own source or outputs",
                            ),
                        ),
                        builder.let(
                            "fb",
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
                        tokens_push(library, out, builder.field(builder.use("fb"), "sql")),
                        tokens_push(library, out, ")"),
                        library.cset("ot", builder.field(builder.use("fb"), "type")),
                    ),
                ),
                (
                    "none",
                    builder.sequence(
                        builder.let(
                            "src", library.call("named_source_build", builder.tuple(context, path, getter("table")))
                        ),
                        library.each(
                            builder.field(builder.use("src"), "type"),
                            "sf",
                            put(
                                library,
                                scope,
                                builder.field(builder.use("sf"), "binding"),
                                builder.field(builder.use("sf"), "type"),
                            ),
                        ),
                        builder.let(
                            "joins", library.call("joins_build", builder.tuple(context, path, getter("join"), scope))
                        ),
                        tokens_push(library, out, "select"),
                        library.if_(getter("distinct"), tokens_push(library, out, "distinct")),
                        library.if_(
                            library.eq(library.len_(getter("returning")), library.int_(0)),
                            context_error(
                                library, context, path, "Select must have at least one output, but outputs are empty"
                            ),
                        ),
                        library.cset(
                            "ot",
                            library.call(
                                "returning_values_build",
                                builder.tuple(context, path, scope, out, getter("returning"), result_count),
                            ),
                        ),
                        library.if_(
                            library.not_(library.is_tag(builder.field(getter("table"), "source"), ["empty"])),
                            tokens_push(library, out, "from"),
                            tokens_push(library, out, builder.field(builder.use("src"), "sql")),
                            tokens_push(library, out, builder.use("joins")),
                        ),
                        where_clause(library, out, context, path, getter("where_"), scope),
                        *group_scope(library, scope, library.cv("ot")),
                        group_having(library, out, context, path, getter("group"), getter("having")),
                        library.if_(
                            library.lt(library.int_(0), library.len_(getter("windows"))),
                            tokens_push(library, out, "window"),
                            counted(
                                library,
                                "wi",
                                getter("windows"),
                                "nw",
                                comma(library, out, builder.use("wi")),
                                builder.let(
                                    "wsql",
                                    library.call(
                                        "window_spec_build",
                                        builder.tuple(
                                            context,
                                            path_push(
                                                library, path, "Window ", builder.field(builder.use("nw"), "name")
                                            ),
                                            scope,
                                            builder.field(builder.use("nw"), "spec"),
                                        ),
                                    ),
                                ),
                                tokens_push_identifier(library, out, builder.field(builder.use("nw"), "name")),
                                tokens_push(library, out, "as ("),
                                tokens_push(library, out, builder.use("wsql")),
                                tokens_push(library, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("order_scope", library.call("scope_clone", scope)),
            library.each(
                library.cv("ot"),
                "ost",
                library.if_(
                    library.not_(library.eq(builder.field(builder.use("ost"), "binding", "id"), library.s(""))),
                    put(
                        library,
                        builder.use("order_scope"),
                        make_binding(library, builder.field(builder.use("ost"), "binding", "id"), library.s("")),
                        builder.field(builder.use("ost"), "type"),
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
                                library.eq(library.len_(getter("order")), library.int_(0)),
                            ),
                            context_error(library, context, path, "`fetch ... with ties` requires `order by`"),
                        ),
                        tokens_push(library, out, "fetch first"),
                        builder.match_of(
                            builder.field(builder.use("fetch"), "quantity"),
                            "fq",
                            builder.sequence(),
                            (
                                "some",
                                builder.sequence(
                                    library.call("check_limit_arg", builder.tuple(context, path, builder.use("fq"))),
                                    builder.let("fpath", path_push(library, path, "Fetch")),
                                    builder.let(
                                        "fqb", build(library, context, builder.use("fpath"), scope, builder.use("fq"))
                                    ),
                                    library.call(
                                        "check_limit_type",
                                        builder.tuple(
                                            context, builder.use("fpath"), builder.field(builder.use("fqb"), "type")
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("fqb"), "sql")),
                                ),
                            ),
                        ),
                        tokens_push(
                            library,
                            out,
                            library.cond(
                                builder.field(builder.use("fetch"), "with_ties"),
                                library.s("rows with ties"),
                                library.s("rows only"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                getter("lock"),
                "lk",
                builder.sequence(),
                (
                    "some",
                    tokens_push(
                        library,
                        out,
                        library.match(builder.use("lk"), "_", [(tag, library.s(sql)) for tag, sql in LOCKS]),
                    ),
                ),
            ),
            builder.match_of(
                builder.use("with_text"),
                "wt",
                None,
                ("none", library.ret(built(library, library.cv("ot"), text(library, out)))),
                (
                    "some",
                    builder.sequence(
                        builder.let("wrapped", new_tokens(library)),
                        tokens_push(library, builder.use("wrapped"), builder.use("wt")),
                        tokens_push(library, builder.use("wrapped"), text(library, out)),
                        library.ret(built(library, library.cv("ot"), text(library, builder.use("wrapped")))),
                    ),
                ),
            ),
        ]

    library.func(
        "select_build", ("tup", "select", "query_context", ("list", "str"), "res_count"), "built", select_build
    )
    # `s.returning.len() == 1 && is_computed(&s.returning[0].e)`
    library.func(
        "select_computed",
        "select",
        "bool",
        lambda: [
            library.ret(
                library.and_(
                    library.eq(library.len_(library.g(builder.use("arg"), "get_returning")), library.int_(1)),
                    library.call(
                        "is_computed",
                        builder.field(
                            library.get(library.g(builder.use("arg"), "get_returning"), library.int_(0)), "e"
                        ),
                    ),
                )
            )
        ],
    )

    def select_body_build_internal():
        query, context, inject, path, result_count = (
            library.a(0),
            library.a(1),
            library.a(2),
            library.a(3),
            library.a(4),
        )

        def getter(field):
            return library.g(query, "get_" + field)

        out = builder.use("out")
        scope = builder.use("scope")
        return [
            builder.let("src", library.call("named_source_build", builder.tuple(context, path, getter("table")))),
            builder.let("scope", library.call("scope_clone", inject)),
            library.each(
                builder.field(builder.use("src"), "type"),
                "sf",
                put(
                    library,
                    scope,
                    builder.field(builder.use("sf"), "binding"),
                    builder.field(builder.use("sf"), "type"),
                ),
            ),
            builder.let("joins", library.call("joins_build", builder.tuple(context, path, getter("join"), scope))),
            builder.let("out", new_tokens(library)),
            tokens_push(library, out, "select"),
            library.if_(getter("distinct"), tokens_push(library, out, "distinct")),
            library.if_(
                library.eq(library.len_(getter("returning")), library.int_(0)),
                context_error(library, context, path, "Select must have at least one output, but outputs are empty"),
            ),
            library.cell(
                "ot",
                library.call(
                    "returning_values_build",
                    builder.tuple(context, path, scope, out, getter("returning"), result_count),
                ),
            ),
            tokens_push(library, out, "from"),
            tokens_push(library, out, builder.field(builder.use("src"), "sql")),
            tokens_push(library, out, builder.use("joins")),
            where_clause(library, out, context, path, getter("where_"), scope),
            *group_scope(library, scope, library.cv("ot")),
            group_having(library, out, context, path, getter("group"), getter("having")),
            order_clause(library, out, context, path, getter("order"), scope),
            *limit_offset(query, context, path, out, scope, getter, False),
            builder.let(
                "out2",
                library.cond(
                    library.and_(
                        library.lt(library.int_(0), library.len_(getter("junctions"))),
                        library.or_(
                            library.lt(library.int_(0), library.len_(getter("order"))),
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
            junctions_clause(library, builder.use("out2"), context, path, getter("junctions")),
            library.ret(built(library, library.cv("ot"), text(library, builder.use("out2")))),
        ]

    library.func(
        "select_body_build_internal",
        ("tup", "select_body", "query_context", "scope", ("list", "str"), "res_count"),
        "built",
        select_body_build_internal,
    )


# ---- insert.rs, update.rs, delete.rs


def declare_statements(library):
    builder = library.builder

    def field_reference_key(field_reference):
        return library.cat(
            builder.field(field_reference, "table_id"), SEPARATOR, builder.field(field_reference, "field_id")
        )

    def table_scope(alias):
        """`scope`: the table's fields, bound under `alias` (an opt str expr) when given."""
        table_key = library.g(library.a(0), "get_table")
        return [
            builder.let("scope", library.call("scope_new")),
            library.each(
                library.g(builder.use("info"), "fields"),
                "tf",
                put(
                    library,
                    builder.use("scope"),
                    make_binding(
                        library,
                        builder.field(builder.use("tf"), "field_id"),
                        (
                            table_key
                            if alias is None
                            else library.match(alias, "al", [("some", builder.use("al"))], table_key)
                        ),
                    ),
                    builder.field(builder.use("tf"), "type"),
                ),
            ),
        ]

    def missing_check(context, path, seen):
        """Errors for the table's non-optional fields without a default not in `seen` (field ref keys)."""
        return library.each(
            library.g(builder.use("info"), "fields"),
            "tf",
            builder.let(
                "tfr",
                library.mk(
                    "field_ref",
                    entry("field_id", builder.field(builder.use("tf"), "field_id")),
                    entry("table_id", builder.use("tkey")),
                ),
            ),
            library.if_(
                library.and_(
                    library.not_(builder.field(builder.use("tf"), "type", "opt")),
                    library.not_(builder.field(builder.use("tf"), "has_default")),
                    library.not_(
                        contains(library, seen, lambda element: element, field_reference_key(builder.use("tfr")))
                    ),
                ),
                context_error(
                    library,
                    context,
                    path,
                    "Field ",
                    field_ref_debug(library, builder.use("tfr")),
                    " is a non-optional field but is missing in insert",
                ),
            ),
        )

    def insert_build():
        query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)

        def getter(field):
            return library.g(query, "get_" + field)

        out = builder.use("out")

        def table_field(field):
            return library.call("table_field_of", builder.tuple(builder.use("tkey"), builder.use("info"), field))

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
            builder.let("tkey", getter("table")),
            *table_scope(None),
            builder.let("out", new_tokens(library)),
            builder.match_of(
                getter("on_conflict"),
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
            tokens_push_identifier(library, out, library.g(builder.use("info"), "sql_name")),
            builder.let("columns", library.new_list("field_ref")),
            builder.let("rows", library.new_list(("list", "expr"))),
            builder.match_of(
                getter("source"),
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
                        builder.let("scols", builder.field(builder.use("src"), "columns")),
                        builder.let("seen", library.new_list("str")),
                        library.each(
                            builder.use("scols"),
                            "sc",
                            library.ifel(
                                contains(
                                    library,
                                    builder.use("seen"),
                                    lambda element: element,
                                    field_reference_key(builder.use("sc")),
                                ),
                                [
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Duplicate field ",
                                        field_ref_debug(library, builder.use("sc")),
                                        " in insert",
                                    )
                                ],
                                [library.push(builder.use("seen"), field_reference_key(builder.use("sc")))],
                            ),
                        ),
                        missing_check(context, path, builder.use("seen")),
                        tokens_push(library, out, "("),
                        library.cell("good", library.true()),
                        counted(
                            library,
                            "ci",
                            builder.use("scols"),
                            "sc",
                            comma(library, out, builder.use("ci")),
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
                                    tokens_push_identifier(library, out, builder.field(builder.use("fi"), "sql_name")),
                                ),
                            ),
                        ),
                        tokens_push(library, out, ")"),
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
                                    library.len_(builder.use("scols")),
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
                                    library.to_s(library.len_(builder.use("scols"))),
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
                                                table_field(library.get(builder.use("scols"), builder.use("k"))),
                                                "insert column",
                                            ),
                                        ),
                                        builder.let("srets", library.g(builder.use("ssel"), "get_returning")),
                                        library.call(
                                            "check_assignable_expr",
                                            builder.tuple(
                                                library.m(context, "errs"),
                                                path,
                                                builder.field(builder.use("fi"), "type"),
                                                one_binding_type(
                                                    library,
                                                    builder.field(
                                                        library.get(
                                                            builder.field(builder.use("sb"), "type"), builder.use("k")
                                                        ),
                                                        "type",
                                                    ),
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
                        tokens_push(library, out, builder.field(builder.use("sb"), "sql")),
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
                                library.push(builder.use("column_refs"), builder.use("col")),
                                library.ifel(
                                    contains(
                                        library,
                                        builder.use("inserting"),
                                        lambda element: element,
                                        field_reference_key(builder.use("col")),
                                    ),
                                    [
                                        context_error(
                                            library,
                                            context,
                                            path,
                                            "Duplicate field ",
                                            field_ref_debug(library, builder.use("col")),
                                            " in insert",
                                        )
                                    ],
                                    [library.push(builder.use("inserting"), field_reference_key(builder.use("col")))],
                                ),
                            ),
                        ),
                    ),
                ),
                missing_check(context, path, builder.use("inserting")),
                library.if_(
                    library.eq(library.len_(builder.use("column_infos")), library.len_(builder.use("columns"))),
                    tokens_push(library, out, "("),
                    counted(
                        library,
                        "ci",
                        builder.use("column_infos"),
                        "fi",
                        comma(library, out, builder.use("ci")),
                        tokens_push_identifier(library, out, builder.field(builder.use("fi"), "sql_name")),
                    ),
                    tokens_push(library, out, ") values"),
                    counted(
                        library,
                        "rii",
                        builder.use("rows"),
                        "row",
                        builder.module_builder.labeled(
                            "rl",
                            builder.sequence(
                                comma(library, out, builder.use("rii")),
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
                                tokens_push(library, out, "("),
                                library.range_(
                                    library.len_(builder.use("row")),
                                    "k",
                                    comma(library, out, builder.use("k")),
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
                                            field_ref_debug(
                                                library, library.get(builder.use("column_refs"), builder.use("k"))
                                            ),
                                            ")",
                                        ),
                                    ),
                                    builder.let(
                                        "vb",
                                        build(
                                            library,
                                            context,
                                            builder.use("vpath"),
                                            builder.use("scope"),
                                            builder.use("val"),
                                        ),
                                    ),
                                    library.call(
                                        "check_assignable_expr",
                                        builder.tuple(
                                            library.m(context, "errs"),
                                            builder.use("vpath"),
                                            builder.field(builder.use("fi"), "type"),
                                            builder.field(builder.use("vb"), "type"),
                                            library.some("expr", builder.use("val")),
                                        ),
                                    ),
                                    tokens_push(library, out, builder.field(builder.use("vb"), "sql")),
                                ),
                                tokens_push(library, out, ")"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.match_of(
                getter("on_conflict"),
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
                                tokens_push(library, out, "on duplicate key update"),
                                library.m(context, "set_in_duplicate_key_update", library.true()),
                                library.call(
                                    "set_build",
                                    builder.tuple(
                                        context, path, builder.use("scope"), out, builder.use("set"), library.false()
                                    ),
                                ),
                                library.m(context, "set_in_duplicate_key_update", library.false()),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("has_returning", library.lt(library.int_(0), library.len_(getter("returning")))),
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
                        library.lt(library.int_(1), library.len_(builder.use("rows"))),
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
                    library.lt(library.int_(1), library.len_(builder.use("rows"))),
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
            library.ret(built(library, builder.use("out_type"), text(library, out))),
        ]

    library.func(
        "insert_build", ("tup", "insert", "query_context", ("list", "str"), "res_count"), "built", insert_build
    )

    def aliased(query, context):
        return [
            builder.let("info", lookup_table(library, context, library.g(query, "get_table"))),
            *table_scope(library.g(query, "get_alias")),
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
            builder.let(
                "joins",
                library.call(
                    "joins_build",
                    builder.tuple(context, library.a(2), library.g(query, "get_join"), builder.use("scope")),
                ),
            ),
        ]

    def update_build():
        query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)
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
            tokens_push_identifier(library, out, library.g(builder.use("info"), "sql_name")),
            builder.match_of(
                library.g(query, "get_alias"),
                "al",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        tokens_push(library, out, "as"), tokens_push_identifier(library, out, builder.use("al"))
                    ),
                ),
            ),
            tokens_push(library, out, builder.use("joins")),
            tokens_push(library, out, "set"),
            builder.let("values", library.new_list("set_pair")),
            library.each(
                library.g(query, "get_values"),
                "uv",
                library.push(
                    builder.use("values"),
                    builder.match_of(
                        library.g(query, "get_alias"),
                        "al",
                        None,
                        ("none", builder.use("uv")),
                        (
                            "some",
                            library.cond(
                                library.eq(
                                    builder.field(builder.use("uv"), "field", "table_id"), library.g(query, "get_table")
                                ),
                                library.mk(
                                    "set_pair",
                                    entry(
                                        "field",
                                        library.mk(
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
            library.call(
                "set_build",
                builder.tuple(context, path, builder.use("scope"), out, builder.use("values"), library.true()),
            ),
            where_clause(library, out, context, path, library.g(query, "get_where_"), builder.use("scope")),
            library.if_(
                library.and_(
                    library.lt(library.int_(0), library.len_(library.g(query, "get_join"))),
                    library.or_(
                        library.lt(library.int_(0), library.len_(library.g(query, "get_order"))),
                        library.is_some(library.g(query, "get_limit")),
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
                    library.g(query, "get_order"),
                    library.g(query, "get_limit"),
                ),
            ),
            library.ret(built(library, library.new_list("binding_type"), text(library, out))),
        ]

    library.func(
        "update_build", ("tup", "update", "query_context", ("list", "str"), "res_count"), "built", update_build
    )

    def delete_build():
        query, context, path, result_count = library.a(0), library.a(1), library.a(2), library.a(3)
        out = builder.use("out")

        def getter(field):
            return library.g(query, "get_" + field)

        return [
            unknown_table(library, "delete"),
            *aliased(query, context),
            builder.let("out", new_tokens(library)),
            library.ifel(
                library.or_(
                    library.is_some(getter("alias")),
                    library.lt(library.int_(0), library.len_(getter("join"))),
                    library.lt(library.int_(0), library.len_(getter("targets"))),
                ),
                [
                    library.if_(
                        library.or_(
                            library.lt(library.int_(0), library.len_(getter("order"))),
                            library.is_some(getter("limit")),
                            library.lt(library.int_(0), library.len_(getter("returning"))),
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
                    library.ifel(
                        library.eq(library.len_(getter("targets")), library.int_(0)),
                        [
                            tokens_push_identifier(
                                library,
                                out,
                                library.match(
                                    getter("alias"),
                                    "al",
                                    [("some", builder.use("al"))],
                                    library.g(builder.use("info"), "sql_name"),
                                ),
                            )
                        ],
                        [
                            counted(
                                library,
                                "ti",
                                getter("targets"),
                                "tg",
                                comma(library, out, builder.use("ti")),
                                library.if_(
                                    library.and_(
                                        library.not_(
                                            builder.call_method(
                                                library.g(context, "table_aliases"), "has", builder.use("tg")
                                            )
                                        ),
                                        library.not_(has_table(library, context, builder.use("tg"))),
                                    ),
                                    context_error(
                                        library,
                                        context,
                                        path,
                                        "Delete target ",
                                        builder.use("tg"),
                                        " isn't a table or alias in the query",
                                    ),
                                ),
                                tokens_push_identifier(library, out, builder.use("tg")),
                            )
                        ],
                    ),
                    tokens_push(library, out, "from"),
                    tokens_push_identifier(library, out, library.g(builder.use("info"), "sql_name")),
                    builder.match_of(
                        getter("alias"),
                        "al",
                        builder.sequence(),
                        (
                            "some",
                            builder.sequence(
                                tokens_push(library, out, "as"), tokens_push_identifier(library, out, builder.use("al"))
                            ),
                        ),
                    ),
                    tokens_push(library, out, builder.use("joins")),
                ],
                [
                    tokens_push(library, out, "delete from"),
                    tokens_push_identifier(library, out, library.g(builder.use("info"), "sql_name")),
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
            library.ret(built(library, builder.use("out_type"), text(library, out))),
        ]

    library.func(
        "delete_build", ("tup", "delete", "query_context", ("list", "str"), "res_count"), "built", delete_build
    )

    library.func(
        "query_body_build",
        ("tup", "query_body", "query_context", ("list", "str"), "res_count"),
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
                    library.mk("order_by", entry("expr", library.a(0)), entry("order", library.a(1))),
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
                    "o",
                    library.push(library.inner("order"), builder.use("o")),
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
                library.mk("named_window", entry("name", library.a(0)), entry("spec", library.a(1))),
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
        return library.mk(
            "named_source",
            entry("alias", library.some("str", library.g(table, "id"))),
            entry("source", library.variant("join_source", "table", library.g(table, "id"))),
        )

    def new_select(source):
        return new_defaulted(library, "select", source, SELECT_FIELDS)

    def new_select_body(source):
        return new_defaulted(library, "select_body", source, SELECT_BODY_FIELDS)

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
            *duplicate_check(library, "insert", "id"),
            library.ret(
                library.new(
                    "insert",
                    entry("ignore", library.false()),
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
            *duplicate_check(library, "update", "id"),
            library.ret(
                library.new(
                    "update",
                    entry("alias", library.none("str")),
                    entry("join", library.new_list("join")),
                    entry("limit", library.none("expr")),
                    entry("order", library.new_list("order_by")),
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
                    entry("join", library.new_list("join")),
                    entry("limit", library.none("expr")),
                    entry("order", library.new_list("order_by")),
                    entry("returning", library.new_list("returning")),
                    entry("table", library.g(builder.use("arg"), "id")),
                    entry("targets", library.new_list("str")),
                    entry("where_", library.none("expr")),
                )
            )
        ],
    )

    def query(kind, name, result_count, res_name):
        return library.mk(
            "query",
            entry("name", name),
            entry("body", library.variant("query_body", kind, library.a(0))),
            entry("res_count", result_count),
            entry("res_name", res_name),
        )

    for kind in ["delete", "insert", "select", "select_body", "update"]:
        library.func(
            "body_" + kind,
            kind,
            "query_body",
            lambda kind=kind: [library.ret(library.variant("query_body", kind, builder.use("arg")))],
        )
        if kind in ("select_body", "update"):
            continue
        library.func(
            kind + "_build_query",
            ("tup", kind, "str", "res_count"),
            "query",
            lambda kind=kind: [library.ret(query(kind, library.a(1), library.a(2), library.none("str")))],
        )
        library.func(
            kind + "_build_query_named_res",
            ("tup", kind, "str", "res_count", "str"),
            "query",
            lambda kind=kind: [library.ret(query(kind, library.a(1), library.a(2), library.some("str", library.a(3))))],
        )
    # an update returns nothing: its result count is always None
    library.func(
        "update_build_query",
        ("tup", "update", "str"),
        "query",
        lambda: [library.ret(query("update", library.a(1), library.variant("res_count", "none"), library.none("str")))],
    )

    # sources, joins, junctions, ctes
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
    library.func(
        "join_source_subsel",
        "select",
        "join_source",
        lambda: [library.ret(library.variant("join_source", "subsel", builder.use("arg")))],
    )
    # `(param, types, with_ordinality, columns)`
    library.func(
        "join_source_unnest",
        ("tup", "str", ("list", "type"), "bool", ("list", "str")),
        "join_source",
        lambda: [
            library.ret(
                library.variant(
                    "join_source",
                    "unnest",
                    library.mk(
                        "unnest_source",
                        entry("param", library.a(0)),
                        entry("types", library.a(1)),
                        entry("with_ordinality", library.a(2)),
                        entry("columns", library.a(3)),
                    ),
                )
            )
        ],
    )
    library.func(
        "join",
        ("tup", "join_type", "named_source", ("opt", "join_condition")),
        "join",
        lambda: [
            library.ret(
                library.mk(
                    "join", entry("condition", library.a(2)), entry("source", library.a(1)), entry("type", library.a(0))
                )
            )
        ],
    )
    library.func(
        "join_condition_natural",
        "()",
        "join_condition",
        lambda: [library.ret(library.variant("join_condition", "natural"))],
    )
    library.func(
        "join_condition_on",
        "expr",
        "join_condition",
        lambda: [library.ret(library.variant("join_condition", "on", builder.use("arg")))],
    )
    library.func(
        "join_condition_using",
        ("list", "str"),
        "join_condition",
        lambda: [library.ret(library.variant("join_condition", "using", builder.use("arg")))],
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
                        "insert_rows",
                        entry("columns", field_references(library, library.a(0))),
                        entry("rows", library.a(1)),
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
                        entry("columns", field_references(library, library.a(0))),
                        entry("select", library.a(1)),
                    ),
                )
            )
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


# ---- generate: queries against a version


def declare_generate(library):
    builder, module_builder = library.builder, library.module_builder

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
                    builder.let("ft", library.g(builder.use("f"), "type")),
                    library.push(
                        builder.use("fis"),
                        library.mk(
                            "field_info",
                            entry("field_id", library.g(builder.use("f"), "id")),
                            entry(
                                "has_default",
                                library.or_(
                                    builder.field(builder.use("ft"), "auto_increment"),
                                    library.is_some(builder.field(builder.use("ft"), "default")),
                                ),
                            ),
                            entry("sql_name", library.g(builder.use("f"), "id")),
                            entry("type", builder.field(builder.use("ft"), "type")),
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

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    # the SQL split at the markers (`\x01<i>\x01`, `\x01L<i>\x01`, `\x01T<i>\x01`), each marker replaced by its
    # argument (generate's `split(PARAM_MARKER)`)
    library.func(
        "sql_parts",
        ("tup", "str", ("list", "query_arg")),
        ("list", "query_part"),
        lambda: [
            builder.let("parts", library.new_list("query_part")),
            library.cell("cur", builder.list_new(module_builder.types_byte())),
            library.cell("odd", library.false()),
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.a(0)),
                "x",
                library.ifel(
                    library.eq(byte_to_int(builder.use("x")), library.int_(1)),
                    [
                        library.ifel(
                            library.cv("odd"),
                            [
                                builder.let("digits", library.cv("cur")),
                                builder.let(
                                    "start",
                                    library.cond(
                                        library.or_(
                                            library.eq(
                                                byte_to_int(library.get(builder.use("digits"), library.int_(0))),
                                                library.int_(ord("L")),
                                            ),
                                            library.eq(
                                                byte_to_int(library.get(builder.use("digits"), library.int_(0))),
                                                library.int_(ord("T")),
                                            ),
                                        ),
                                        library.int_(1),
                                        library.int_(0),
                                    ),
                                ),
                                library.cell("n", library.int_(0)),
                                library.range_(
                                    library.len_(builder.use("digits")),
                                    "k",
                                    library.if_(
                                        library.not_(library.lt(builder.use("k"), builder.use("start"))),
                                        library.cset(
                                            "n",
                                            library.add(
                                                module_builder.operator_mul(library.cv("n"), library.int_(10)),
                                                library.sub(
                                                    byte_to_int(library.get(builder.use("digits"), builder.use("k"))),
                                                    library.int_(ord("0")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                library.push(
                                    builder.use("parts"),
                                    library.variant("query_part", "arg", library.get(library.a(1), library.cv("n"))),
                                ),
                            ],
                            [
                                library.push(
                                    builder.use("parts"),
                                    library.variant("query_part", "text", library.call("utf8", library.cv("cur"))),
                                )
                            ],
                        ),
                        library.cset("odd", library.not_(library.cv("odd"))),
                        library.cset("cur", builder.list_new(module_builder.types_byte())),
                    ],
                    [library.push(library.cv("cur"), builder.use("x"))],
                ),
            ),
            library.push(
                builder.use("parts"), library.variant("query_part", "text", library.call("utf8", library.cv("cur")))
            ),
            library.ret(builder.use("parts")),
        ],
    )

    def build_query():
        query = library.a(1)
        return [
            *query_head(library, query),
            builder.let("errs2", library.m(builder.use("qc"), "errs")),
            builder.let("returns", library.new_list("column")),
            builder.let(
                "single",
                library.and_(
                    library.eq(library.len_(builder.field(builder.use("res"), "type")), library.int_(1)),
                    library.not_(library.is_some(builder.field(query, "res_name"))),
                ),
            ),
            counted(
                library,
                "ri",
                builder.field(builder.use("res"), "type"),
                "rt",
                builder.module_builder.labeled(
                    "rl",
                    builder.sequence(
                        *column_checks(library, "errs2"),
                    ),
                ),
            ),
            query_errors(library, "errs2"),
            library.ret(
                library.variant(
                    "query_res",
                    "ok",
                    library.mk(
                        "query_out",
                        entry("name", builder.field(query, "name")),
                        entry(
                            "parts",
                            library.call(
                                "sql_parts",
                                builder.tuple(
                                    builder.field(builder.use("res"), "sql"), library.g(builder.use("qc"), "query_args")
                                ),
                            ),
                        ),
                        entry("args", library.g(builder.use("qc"), "args")),
                        entry("returns", builder.use("returns")),
                        entry("res_count", builder.field(query, "res_count")),
                        entry("res_name", builder.field(query, "res_name")),
                    ),
                )
            ),
        ]

    library.func("build_query", ("tup", "version", "query"), "query_res", build_query)
    # the statement's text against the version, errors dropped (`build_migration`)
    for kind in ["insert", "update", "delete"]:
        library.func(
            kind + "_build_migration",
            ("tup", kind, "version"),
            "str",
            lambda kind=kind: [
                builder.let(
                    "qc",
                    library.call(
                        "query_context_new",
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
        library.func(
            "primitive_" + tag, "()", "type_prim", lambda tag=tag: [library.ret(library.variant("type_prim", tag))]
        )
    for tag, _, _ in FOREIGN_KEY_ACTIONS:
        library.func(
            "foreign_key_action_" + tag,
            "()",
            "foreign_key_action",
            lambda tag=tag: [library.ret(library.variant("foreign_key_action", tag))],
        )
