"""good-ormning-sqlite.atz, migration part: the node operations of `sqlite/graph/*.rs` and `migrate`, the
migration half of the crate's `generate` (good-ormning's `sqlite/mod.rs`)."""

from ..eco_mb import entry
from . import migrate_common
from .common import find
from .schema_common import GRAPH_ID_FIELD, GRAPH_ID_TABLE, SEPARATOR, graph_id


def declare(library):
    builder = library.builder

    def new_tokens():
        return library.call("tokens_new")

    def field_of(table, key):
        return library.unwrap(
            find(library, library.g(table, "fields"), lambda field: library.g(field, "key"), key, "field"),
            "field missing",
        )

    def table_of(version, key):
        return library.unwrap(
            find(library, library.g(version, "tables"), lambda table: library.g(table, "id"), key, "table"),
            "table missing",
        )

    def context_field(field):
        return library.g(library.a(0), field)

    def push_statement(tokens):
        return library.push(context_field("statements"), library.m(tokens, "text"))

    # ---- table

    def table_create():
        node = library.a(1)
        definition = library.g(node, "def")
        return [
            builder.let("t", new_tokens()),
            library.m(builder.use("t"), "s", library.s("create table")),
            library.m(builder.use("t"), "id", library.g(definition, "id")),
            library.m(builder.use("t"), "s", library.s("(")),
            library.cell("first", library.true()),
            library.each(
                library.g(definition, "fields"),
                "f",
                builder.module_builder.labeled(
                    "fl",
                    builder.sequence(
                        library.if_(
                            library.eq(library.g(builder.use("f"), "key"), library.s("rowid")),
                            library.if_(
                                library.eq(library.g(builder.use("f"), "id"), library.s("rowid")),
                                builder.module_builder.return_label("fl"),
                            ),
                            library.if_(
                                library.not_(library.cv("first")), library.m(builder.use("t"), "s", library.s(","))
                            ),
                            library.cset("first", library.false()),
                            library.m(builder.use("t"), "id", library.g(builder.use("f"), "id")),
                            library.m(builder.use("t"), "s", library.s("integer primary key")),
                            builder.module_builder.return_label("fl"),
                        ),
                        library.if_(
                            library.not_(library.cv("first")), library.m(builder.use("t"), "s", library.s(","))
                        ),
                        library.cset("first", library.false()),
                        library.m(builder.use("t"), "id", library.g(builder.use("f"), "id")),
                        library.m(
                            builder.use("t"),
                            "s",
                            library.call(
                                "to_sql_type",
                                builder.field(library.g(builder.use("f"), "type"), "type", "type", "type"),
                            ),
                        ),
                        library.if_(
                            library.not_(builder.field(library.g(builder.use("f"), "type"), "type", "opt")),
                            library.m(builder.use("t"), "s", library.s("not null")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "rowid_alias",
                library.match(
                    find(
                        library,
                        library.g(definition, "fields"),
                        lambda field: library.g(field, "key"),
                        library.s("rowid"),
                        "field",
                    ),
                    "rf",
                    [
                        ("some", library.not_(library.eq(library.g(builder.use("rf"), "id"), library.s("rowid")))),
                        ("none", library.false()),
                    ],
                ),
            ),
            library.each(
                library.g(node, "constraints"),
                "c",
                builder.module_builder.labeled(
                    "cl",
                    builder.sequence(
                        builder.match_of(
                            library.g(builder.use("c"), "type"),
                            "pk",
                            builder.sequence(),
                            (
                                "primary_key",
                                library.if_(
                                    library.and_(
                                        library.eq(
                                            library.len_(builder.field(builder.use("pk"), "fields")), library.int_(1)
                                        ),
                                        library.eq(
                                            library.get(builder.field(builder.use("pk"), "fields"), library.int_(0)),
                                            library.s("rowid"),
                                        ),
                                        builder.use("rowid_alias"),
                                    ),
                                    builder.module_builder.return_label("cl"),
                                ),
                            ),
                        ),
                        library.if_(
                            library.not_(library.cv("first")), library.m(builder.use("t"), "s", library.s(","))
                        ),
                        library.cset("first", library.false()),
                        builder.match_of(
                            library.g(builder.use("c"), "type"),
                            "ct",
                            None,
                            (
                                "primary_key",
                                builder.sequence(
                                    library.m(builder.use("t"), "s", library.s("primary key (")),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("t"),
                                        builder.field(builder.use("ct"), "fields"),
                                        "pf",
                                        lambda key: library.g(field_of(definition, key), "id"),
                                    ),
                                    library.m(builder.use("t"), "s", library.s(")")),
                                ),
                            ),
                            (
                                "foreign_key",
                                builder.sequence(
                                    library.m(builder.use("t"), "s", library.s("foreign key (")),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("t"),
                                        builder.field(builder.use("ct"), "fields"),
                                        "lf",
                                        lambda pair: library.g(
                                            field_of(definition, library.tuple_element(pair, 0)), "id"
                                        ),
                                    ),
                                    library.m(builder.use("t"), "s", library.s(") references")),
                                    library.m(
                                        builder.use("t"),
                                        "id",
                                        builder.call_method(
                                            context_field("table_sql_names"),
                                            "get",
                                            builder.field(builder.use("ct"), "remote_table"),
                                        ),
                                    ),
                                    library.m(builder.use("t"), "s", library.s("(")),
                                    builder.let(
                                        "remote",
                                        table_of(
                                            context_field("version"), builder.field(builder.use("ct"), "remote_table")
                                        ),
                                    ),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("t"),
                                        builder.field(builder.use("ct"), "fields"),
                                        "rf2",
                                        lambda pair: library.g(
                                            field_of(builder.use("remote"), library.tuple_element(pair, 1)), "id"
                                        ),
                                    ),
                                    library.m(builder.use("t"), "s", library.s(")")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.m(builder.use("t"), "s", library.s(")")),
            push_statement(builder.use("t")),
            library.each(
                library.g(node, "indices"),
                "ix",
                builder.let("it", new_tokens()),
                library.m(builder.use("it"), "s", library.s("create")),
                library.if_(
                    library.g(builder.use("ix"), "unique"), library.m(builder.use("it"), "s", library.s("unique"))
                ),
                library.m(builder.use("it"), "s", library.s("index")),
                library.m(builder.use("it"), "id", library.g(builder.use("ix"), "id")),
                library.m(builder.use("it"), "s", library.s("on")),
                library.m(builder.use("it"), "id", library.g(definition, "id")),
                library.m(builder.use("it"), "s", library.s("(")),
                migrate_common.comma_identifiers(
                    library,
                    builder.use("it"),
                    library.g(builder.use("ix"), "fields"),
                    "xf",
                    lambda key: library.g(field_of(definition, key), "id"),
                ),
                library.m(builder.use("it"), "s", library.s(")")),
                push_statement(builder.use("it")),
            ),
        ]

    library.func("table_create", ("tup", "migrate_context", "node_table"), None, table_create)

    # ---- field

    def field_path():
        return library.new_list(
            "str",
            library.cat(
                builder.field(library.a(1), "table_id"), ".", library.g(builder.field(library.a(1), "def"), "id")
            ),
        )

    def field_create():
        node = library.a(1)
        definition = builder.field(node, "def")
        field_type = library.g(definition, "type")
        return [
            builder.let("path", field_path()),
            library.if_(
                library.is_tag(builder.field(field_type, "type", "type", "type"), ["auto"]),
                library.m(
                    context_field("errs"),
                    "err",
                    builder.tuple(
                        builder.use("path"), library.s("Auto (serial) fields can't be added after table creation")
                    ),
                ),
            ),
            builder.let("t", new_tokens()),
            library.m(builder.use("t"), "s", library.s("alter table")),
            library.m(builder.use("t"), "id", builder.field(node, "table_id")),
            library.m(builder.use("t"), "s", library.s("add column")),
            library.m(builder.use("t"), "id", library.g(definition, "id")),
            library.m(
                builder.use("t"), "s", library.call("to_sql_type", builder.field(field_type, "type", "type", "type"))
            ),
            library.if_(
                library.not_(builder.field(field_type, "type", "opt")),
                builder.match_of(
                    builder.field(field_type, "migration_default"),
                    "dflt",
                    None,
                    (
                        "some",
                        builder.sequence(
                            library.m(builder.use("t"), "s", library.s("not null default")),
                            library.m(builder.use("t"), "s", library.s("(")),
                            library.m(
                                builder.use("t"),
                                "s",
                                library.call(
                                    "migration_default_sql",
                                    builder.tuple(
                                        library.a(0),
                                        builder.use("path"),
                                        builder.field(node, "table_id"),
                                        definition,
                                        builder.use("dflt"),
                                    ),
                                ),
                            ),
                            library.m(builder.use("t"), "s", library.s(")")),
                        ),
                    ),
                    (
                        "none",
                        library.m(
                            context_field("errs"),
                            "err",
                            builder.tuple(builder.use("path"), library.s("New column missing default")),
                        ),
                    ),
                ),
            ),
            push_statement(builder.use("t")),
        ]

    library.func("field_create", ("tup", "migrate_context", "node_field"), None, field_create)

    # ---- index

    library.func(
        "index_create",
        ("tup", "migrate_context", "node_index"),
        None,
        lambda: [
            builder.let("d", builder.field(library.a(1), "def")),
            builder.let("t", new_tokens()),
            library.m(builder.use("t"), "s", library.s("create")),
            library.if_(library.g(builder.use("d"), "unique"), library.m(builder.use("t"), "s", library.s("unique"))),
            library.m(builder.use("t"), "s", library.s("index")),
            library.m(builder.use("t"), "id", library.g(builder.use("d"), "id")),
            library.m(builder.use("t"), "s", library.s("on")),
            library.m(builder.use("t"), "id", builder.field(library.a(1), "table_id")),
            library.m(builder.use("t"), "s", library.s("(")),
            builder.let("tbl", table_of(context_field("version"), builder.field(library.a(1), "table_id"))),
            migrate_common.comma_identifiers(
                library,
                builder.use("t"),
                library.g(builder.use("d"), "fields"),
                "xf",
                lambda key: library.g(field_of(builder.use("tbl"), key), "id"),
            ),
            library.m(builder.use("t"), "s", library.s(")")),
            push_statement(builder.use("t")),
        ],
    )

    # ---- dispatch

    def constraint_error(verb):
        return library.m(
            context_field("errs"),
            "err",
            builder.tuple(
                library.new_list(
                    "str",
                    library.cat(
                        builder.field(builder.use("n"), "table_id"),
                        ".",
                        library.g(builder.field(builder.use("n"), "def"), "id"),
                    ),
                ),
                library.s(
                    "Sqlite can't "
                    + verb
                    + " or change constraints on an existing table. Instead create a new table with the desired"
                    " constraints, copy the data over in the `migrate` callback, then drop the old table in a later"
                    " version."
                ),
            ),
        )

    library.func(
        "node_create",
        ("tup", "migrate_context", "node"),
        None,
        lambda: [
            library.match(
                library.a(1),
                "n",
                [
                    ("table", library.call("table_create", builder.tuple(library.a(0), builder.use("n")))),
                    ("field", library.call("field_create", builder.tuple(library.a(0), builder.use("n")))),
                    ("index", library.call("index_create", builder.tuple(library.a(0), builder.use("n")))),
                    ("constraint", constraint_error("add")),
                ],
            )
        ],
    )
    library.func(
        "node_delete",
        ("tup", "migrate_context", "node"),
        None,
        lambda: [
            library.match(
                library.a(1),
                "n",
                [
                    (
                        "table",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "drop table",
                            ("id", library.g(library.g(builder.use("n"), "def"), "id")),
                        ),
                    ),
                    (
                        "field",
                        library.if_(
                            library.not_(
                                library.eq(library.g(builder.field(builder.use("n"), "def"), "id"), library.s("rowid"))
                            ),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter table",
                                ("id", builder.field(builder.use("n"), "table_id")),
                                "drop column",
                                ("id", library.g(builder.field(builder.use("n"), "def"), "id")),
                            ),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "drop index",
                            ("id", library.g(builder.field(builder.use("n"), "def"), "id")),
                        ),
                    ),
                    ("constraint", constraint_error("remove")),
                ],
            )
        ],
    )
    library.func(
        "node_update",
        ("tup", "migrate_context", "node", "node"),
        None,
        lambda: [
            library.match(
                library.a(1),
                "n",
                [
                    (
                        "table",
                        library.match(
                            library.a(2),
                            "o",
                            [
                                (
                                    "table",
                                    library.if_(
                                        library.not_(
                                            library.eq(
                                                library.g(library.g(builder.use("o"), "def"), "id"),
                                                library.g(library.g(builder.use("n"), "def"), "id"),
                                            )
                                        ),
                                        migrate_common.statement(
                                            library,
                                            push_statement,
                                            "alter table",
                                            ("id", library.g(library.g(builder.use("o"), "def"), "id")),
                                            "rename to",
                                            ("id", library.g(library.g(builder.use("n"), "def"), "id")),
                                        ),
                                    ),
                                )
                            ],
                            library.panic("update across node kinds"),
                        ),
                    ),
                    (
                        "field",
                        library.match(
                            library.a(2),
                            "o",
                            [
                                (
                                    "field",
                                    library.if_(
                                        library.not_(
                                            library.eq(
                                                library.g(builder.field(builder.use("n"), "def"), "id"),
                                                library.g(builder.field(builder.use("o"), "def"), "id"),
                                            )
                                        ),
                                        migrate_common.statement(
                                            library,
                                            push_statement,
                                            "alter table",
                                            ("id", builder.field(builder.use("n"), "table_id")),
                                            "rename column",
                                            ("id", library.g(builder.field(builder.use("o"), "def"), "id")),
                                            "to",
                                            ("id", library.g(builder.field(builder.use("n"), "def"), "id")),
                                        ),
                                    ),
                                )
                            ],
                            library.panic("update across node kinds"),
                        ),
                    ),
                    (
                        "index",
                        library.if_(
                            library.not_(library.is_tag(library.a(2), ["index"])),
                            library.panic("update across node kinds"),
                        ),
                    ),
                    (
                        "constraint",
                        library.if_(
                            library.not_(library.is_tag(library.a(2), ["constraint"])),
                            library.panic("update across node kinds"),
                        ),
                    ),
                ],
            )
        ],
    )

    library.func(
        "node_apply",
        ("tup", "migrate_context", ("list", "op")),
        None,
        lambda: [
            library.ifel(
                library.eq(library.len_(library.a(1)), library.int_(1)),
                [
                    library.match(
                        library.get(library.a(1), library.int_(0)),
                        "op",
                        [
                            ("create", library.call("node_create", builder.tuple(library.a(0), builder.use("op")))),
                            ("delete", library.call("node_delete", builder.tuple(library.a(0), builder.use("op")))),
                            (
                                "update",
                                library.call(
                                    "node_update",
                                    builder.tuple(
                                        library.a(0),
                                        builder.field(builder.use("op"), "new"),
                                        builder.field(builder.use("op"), "old"),
                                    ),
                                ),
                            ),
                        ],
                    )
                ],
                [
                    builder.let("parts", library.new_list("str")),
                    library.each(
                        library.a(1),
                        "op",
                        library.push(
                            builder.use("parts"),
                            library.match(
                                builder.use("op"),
                                "o",
                                [
                                    (
                                        "create",
                                        library.cat("create ", migrate_common.describe(library, builder.use("o"))),
                                    ),
                                    (
                                        "delete",
                                        library.cat("delete ", migrate_common.describe(library, builder.use("o"))),
                                    ),
                                    (
                                        "update",
                                        library.cat(
                                            "update ",
                                            migrate_common.describe(library, builder.field(builder.use("o"), "new")),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                    ),
                    library.m(
                        context_field("errs"),
                        "err",
                        builder.tuple(
                            library.new_list("str"),
                            library.cat(
                                "These schema changes depend on each other and can't be ordered, split them across"
                                " versions: ",
                                library.join(builder.use("parts"), ", "),
                            ),
                        ),
                    ),
                ],
            )
        ],
    )

    # ---- comparisons

    def strings_equal(left, right):
        return library.call("strings_equal", builder.tuple(left, right))

    library.func(
        "strings_equal",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                library.if_(
                    library.not_(
                        library.eq(
                            library.get(library.a(0), builder.use("i")), library.get(library.a(1), builder.use("i"))
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    library.func(
        "pairs_equal",
        ("tup", ("list", ("tup", "str", "str")), ("list", ("tup", "str", "str"))),
        "bool",
        lambda: [
            library.if_(
                library.not_(library.eq(library.len_(library.a(0)), library.len_(library.a(1)))),
                library.ret(library.false()),
            ),
            library.range_(
                library.len_(library.a(0)),
                "i",
                builder.let("x", library.get(library.a(0), builder.use("i"))),
                builder.let("y", library.get(library.a(1), builder.use("i"))),
                library.if_(
                    library.not_(
                        library.and_(
                            library.eq(
                                library.tuple_element(builder.use("x"), 0), library.tuple_element(builder.use("y"), 0)
                            ),
                            library.eq(
                                library.tuple_element(builder.use("x"), 1), library.tuple_element(builder.use("y"), 1)
                            ),
                        )
                    ),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    library.func(
        "constraint_type_equal",
        ("tup", "constraint_type", "constraint_type"),
        "bool",
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "x",
                    [
                        (
                            "primary_key",
                            library.match(
                                library.a(1),
                                "y",
                                [
                                    (
                                        "primary_key",
                                        strings_equal(
                                            builder.field(builder.use("x"), "fields"),
                                            builder.field(builder.use("y"), "fields"),
                                        ),
                                    )
                                ],
                                library.false(),
                            ),
                        ),
                        (
                            "foreign_key",
                            library.match(
                                library.a(1),
                                "y",
                                [
                                    (
                                        "foreign_key",
                                        library.and_(
                                            library.eq(
                                                builder.field(builder.use("x"), "remote_table"),
                                                builder.field(builder.use("y"), "remote_table"),
                                            ),
                                            library.call(
                                                "pairs_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "fields"),
                                                    builder.field(builder.use("y"), "fields"),
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                                library.false(),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def created_table(table_id):
        return builder.call_method(library.a(2), "has", graph_id(library, GRAPH_ID_TABLE, table_id))

    def comparison(tag):
        return library.variant("comparison", tag)

    def same_kind(kind, body):
        return library.match(library.a(1), "o", [(kind, body)], library.panic("compare across node kinds"))

    library.func(
        "node_compare",
        ("tup", "node", "node", ("map", "str", "int_box")),
        "comparison",
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "n",
                    [
                        (
                            "table",
                            same_kind(
                                "table",
                                library.cond(
                                    library.not_(
                                        library.eq(
                                            library.g(library.g(builder.use("o"), "def"), "id"),
                                            library.g(library.g(builder.use("n"), "def"), "id"),
                                        )
                                    ),
                                    comparison("update"),
                                    comparison("do_nothing"),
                                ),
                            ),
                        ),
                        (
                            "field",
                            same_kind(
                                "field",
                                library.block_value(
                                    builder.let(
                                        "t",
                                        builder.field(
                                            library.g(builder.field(builder.use("n"), "def"), "type"), "type"
                                        ),
                                    ),
                                    builder.let(
                                        "ot",
                                        builder.field(
                                            library.g(builder.field(builder.use("o"), "def"), "type"), "type"
                                        ),
                                    ),
                                    library.cond(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        comparison("recreate"),
                                        library.cond(
                                            library.or_(
                                                library.not_(
                                                    library.eq(
                                                        builder.field(builder.use("t"), "opt"),
                                                        builder.field(builder.use("ot"), "opt"),
                                                    )
                                                ),
                                                library.not_(
                                                    library.call(
                                                        "primitive_equal",
                                                        builder.tuple(
                                                            builder.field(builder.use("t"), "type", "type"),
                                                            builder.field(builder.use("ot"), "type", "type"),
                                                        ),
                                                    )
                                                ),
                                            ),
                                            comparison("recreate"),
                                            library.cond(
                                                library.or_(
                                                    library.not_(
                                                        library.eq(
                                                            library.g(builder.field(builder.use("n"), "def"), "id"),
                                                            library.g(builder.field(builder.use("o"), "def"), "id"),
                                                        )
                                                    ),
                                                    library.not_(
                                                        library.eq(
                                                            builder.field(builder.use("n"), "table_id"),
                                                            builder.field(builder.use("o"), "table_id"),
                                                        )
                                                    ),
                                                ),
                                                comparison("update"),
                                                comparison("do_nothing"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "index",
                            same_kind(
                                "index",
                                library.cond(
                                    library.or_(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        library.not_(
                                            library.eq(
                                                library.g(builder.field(builder.use("n"), "def"), "id"),
                                                library.g(builder.field(builder.use("o"), "def"), "id"),
                                            )
                                        ),
                                        library.not_(
                                            library.eq(
                                                library.g(builder.field(builder.use("n"), "def"), "unique"),
                                                library.g(builder.field(builder.use("o"), "def"), "unique"),
                                            )
                                        ),
                                        library.not_(
                                            strings_equal(
                                                builder.field(builder.use("n"), "fields_old_ids"),
                                                library.g(builder.field(builder.use("o"), "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    comparison("recreate"),
                                    comparison("do_nothing"),
                                ),
                            ),
                        ),
                        (
                            "constraint",
                            same_kind(
                                "constraint",
                                library.cond(
                                    library.or_(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        library.not_(
                                            library.call(
                                                "constraint_type_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("n"), "type_old_ids"),
                                                    library.g(builder.field(builder.use("o"), "def"), "type"),
                                                ),
                                            )
                                        ),
                                    ),
                                    comparison("recreate"),
                                    comparison("do_nothing"),
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def same_table(payload):
        return library.eq(builder.field(payload, "table_id"), library.g(builder.use("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra):
            return (
                kind,
                library.cond(
                    same_table(builder.use("x")),
                    library.block_value(*extra, library.none("node")),
                    library.some("node", library.a(1)),
                ),
            )

        cases = [
            absorb("field", []),
            absorb(
                "constraint",
                (
                    [library.m(builder.use("root"), "put_constraint", builder.field(builder.use("x"), "def"))]
                    if create
                    else []
                ),
            ),
            absorb(
                "index",
                [library.m(builder.use("root"), "put_index", builder.field(builder.use("x"), "def"))] if create else [],
            ),
            ("table", library.some("node", library.a(1))),
        ]
        return [
            library.ret(
                library.match(
                    library.a(0),
                    "root",
                    [("table", library.match(library.a(1), "x", cases))],
                    library.some("node", library.a(1)),
                )
            )
        ]

    library.func("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    library.func("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))
    library.func(
        "node_names",
        ("tup", "node", "bool"),
        ("list", "str"),
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "n",
                    [
                        (
                            "table",
                            library.new_list(
                                "str", library.cat("t", SEPARATOR, library.g(library.g(builder.use("n"), "def"), "id"))
                            ),
                        ),
                        (
                            "field",
                            library.new_list(
                                "str",
                                library.cat(
                                    "c",
                                    SEPARATOR,
                                    library.cond(
                                        library.a(1),
                                        builder.field(builder.use("n"), "table_id"),
                                        library.option_or(
                                            builder.field(builder.use("n"), "table_renamed_from"),
                                            "trf",
                                            builder.field(builder.use("n"), "table_id"),
                                        ),
                                    ),
                                    SEPARATOR,
                                    library.g(builder.field(builder.use("n"), "def"), "id"),
                                ),
                            ),
                        ),
                        ("constraint", library.new_list("str")),
                        (
                            "index",
                            library.new_list(
                                "str",
                                library.cat("i", SEPARATOR, library.g(builder.field(builder.use("n"), "def"), "id")),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_INDEX

    library.func(
        "node_renamed_from",
        "node",
        ("opt", "str"),
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "n",
                    [
                        (
                            "table",
                            library.match(
                                library.g(library.g(builder.use("n"), "def"), "renamed_from"),
                                "rf",
                                [
                                    ("some", library.some("str", graph_id(library, GRAPH_ID_TABLE, builder.use("rf")))),
                                    ("none", library.none("str")),
                                ],
                            ),
                        ),
                        ("field", migrate_common.child_renamed(library, builder.use("n"), GRAPH_ID_FIELD)),
                        ("constraint", migrate_common.child_renamed(library, builder.use("n"), GRAPH_ID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(library, builder.use("n"), GRAPH_ID_INDEX)),
                    ],
                )
            )
        ],
    )

    # ---- migrate (the migration half of the crate's `generate`)

    library.record("migration_version", [("version", "long"), ("statements", ("list", "str"))])
    library.record(
        "migration",
        [
            ("initialize", ("list", "str")),
            ("get_version", "str"),
            ("set_version", "str"),
            ("versions", ("list", "migration_version")),
        ],
    )
    library.union("migration_res", [("ok", "migration"), ("err", ("list", "str"))])

    def error_one(message):
        return library.variant("migration_res", "err", library.new_list("str", message))

    library.func(
        "migrate",
        ("list", ("tup", "long", "version")),
        "migration_res",
        lambda: [
            library.if_(
                library.eq(library.len_(builder.use("arg")), library.int_(0)),
                library.ret(error_one(library.s("No versions provided"))),
            ),
            builder.let("seen", library.new_list("long")),
            library.each(
                builder.use("arg"),
                "pv",
                library.each(
                    builder.use("seen"),
                    "sv",
                    library.if_(
                        library.eq(builder.use("sv"), library.tuple_element(builder.use("pv"), 0)),
                        library.ret(
                            error_one(
                                library.cat(
                                    "Version ",
                                    library.to_s(library.tuple_element(builder.use("pv"), 0)),
                                    " was provided multiple times",
                                )
                            )
                        ),
                    ),
                ),
                library.push(builder.use("seen"), library.tuple_element(builder.use("pv"), 0)),
                library.if_(
                    library.not_(library.g(library.tuple_element(builder.use("pv"), 1), "built")),
                    library.panic(
                        "Version ", library.to_s(library.tuple_element(builder.use("pv"), 0)), " was not built"
                    ),
                ),
            ),
            builder.let("errs", library.call("errs_new")),
            builder.let("versions", library.new_list("migration_version")),
            library.cell("prev", library.none("version")),
            library.cell("prev_i", library.none("long")),
            library.each(
                builder.use("arg"),
                "pv",
                builder.let("vi", library.tuple_element(builder.use("pv"), 0)),
                builder.let("version", library.tuple_element(builder.use("pv"), 1)),
                builder.let(
                    "path", library.new_list("str", library.cat("Migration to ", library.to_s(builder.use("vi"))))
                ),
                builder.match_of(
                    library.cv("prev_i"),
                    "pi",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.not_(
                                library.eq(builder.use("vi"), library.add(builder.use("pi"), library.long(1)))
                            ),
                            library.m(
                                builder.use("errs"),
                                "err",
                                builder.tuple(
                                    builder.use("path"),
                                    library.cat(
                                        "Version numbers are not consecutive (",
                                        library.to_s(builder.use("pi")),
                                        " to ",
                                        library.to_s(builder.use("vi")),
                                        ") - was an intermediate version deleted?",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("names", library.new_map("str", "str")),
                library.each(
                    library.g(builder.use("version"), "tables"),
                    "t",
                    builder.call_method(
                        builder.use("names"),
                        "put",
                        builder.tuple(library.g(builder.use("t"), "id"), library.g(builder.use("t"), "id")),
                    ),
                ),
                builder.let(
                    "state",
                    library.new(
                        "migrate_context",
                        entry("errs", builder.use("errs")),
                        entry("statements", library.new_list("str")),
                        entry("table_sql_names", builder.use("names")),
                        entry("version", builder.use("version")),
                    ),
                ),
                builder.let("current", library.call("to_migrate_nodes", builder.use("version"))),
                builder.let(
                    "prev_nodes",
                    library.match(
                        library.cv("prev"),
                        "pvv",
                        [
                            (
                                "some",
                                library.some(
                                    ("list", "graph_entry"), library.call("to_migrate_nodes", builder.use("pvv"))
                                ),
                            ),
                            ("none", library.none(("list", "graph_entry"))),
                        ],
                    ),
                ),
                library.call(
                    "migrate_graph",
                    builder.tuple(builder.use("state"), builder.use("prev_nodes"), builder.use("current")),
                ),
                library.push(
                    builder.use("versions"),
                    library.mk(
                        "migration_version",
                        entry("version", builder.use("vi")),
                        entry("statements", library.g(builder.use("state"), "statements")),
                    ),
                ),
                library.cset("prev", library.some("version", builder.use("version"))),
                library.cset("prev_i", library.some("long", builder.use("vi"))),
            ),
            library.if_(
                library.lt(library.int_(0), library.len_(library.g(builder.use("errs"), "messages"))),
                library.ret(library.variant("migration_res", "err", library.g(builder.use("errs"), "messages"))),
            ),
            library.ret(
                library.variant(
                    "migration_res",
                    "ok",
                    library.mk(
                        "migration",
                        entry(
                            "initialize",
                            library.new_list(
                                "str",
                                library.s(
                                    "create table if not exists __good_version (rid int primary key, version bigint not"
                                    " null, lock int not null);"
                                ),
                                library.s(
                                    "insert into __good_version (rid, version, lock) values (0, -1, 0) on conflict do"
                                    " nothing;"
                                ),
                            ),
                        ),
                        entry("get_version", library.s("select version from __good_version where rid = 0")),
                        entry("set_version", library.s("update __good_version set version = ?")),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
