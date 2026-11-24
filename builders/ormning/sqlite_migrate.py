"""good-ormning-sqlite.atz, migration part: the node operations of `sqlite/graph/*.rs` and `migrate`, the
migration half of the crate's `generate` (good-ormning's `sqlite/mod.rs`)."""

from ..source_builder import entry
from . import migrate_common
from .common import find
from .schema_common import GRAPH_ID_FIELD, GRAPH_ID_TABLE, SEPARATOR, graph_id


def declare(library):
    builder = library.builder

    def new_tokens():
        return library.call("tokens_new")

    def field_of(table, key):
        return library.unwrap(
            find(
                library, library.accessor(table, "fields"), lambda field: library.accessor(field, "key"), key, "field"
            ),
            "field missing",
        )

    def table_of(version, key):
        return library.unwrap(
            find(
                library, library.accessor(version, "tables"), lambda table: library.accessor(table, "id"), key, "table"
            ),
            "table missing",
        )

    def context_field(field):
        return library.accessor(library.argument_element(0), field)

    def push_statement(tokens):
        return library.push(context_field("statements"), library.call_method(tokens, "text"))

    # ---- table

    def table_create():
        node = library.argument_element(1)
        definition = library.accessor(node, "def")
        return [
            builder.let("tokens", new_tokens()),
            library.call_method(builder.use("tokens"), "s", library.string("create table")),
            library.call_method(builder.use("tokens"), "id", library.accessor(definition, "id")),
            library.call_method(builder.use("tokens"), "s", library.string("(")),
            library.cell("first", library.true()),
            library.each(
                library.accessor(definition, "fields"),
                "field",
                builder.module_builder.labeled(
                    "field_iteration",
                    builder.sequence(
                        library.if_(
                            library.equal(library.accessor(builder.use("field"), "key"), library.string("rowid")),
                            library.if_(
                                library.equal(library.accessor(builder.use("field"), "id"), library.string("rowid")),
                                builder.module_builder.return_label("field_iteration"),
                            ),
                            library.if_(
                                library.not_(library.cell_value("first")),
                                library.call_method(builder.use("tokens"), "s", library.string(",")),
                            ),
                            library.cell_set("first", library.false()),
                            library.call_method(
                                builder.use("tokens"), "id", library.accessor(builder.use("field"), "id")
                            ),
                            library.call_method(builder.use("tokens"), "s", library.string("integer primary key")),
                            builder.module_builder.return_label("field_iteration"),
                        ),
                        library.if_(
                            library.not_(library.cell_value("first")),
                            library.call_method(builder.use("tokens"), "s", library.string(",")),
                        ),
                        library.cell_set("first", library.false()),
                        library.call_method(builder.use("tokens"), "id", library.accessor(builder.use("field"), "id")),
                        library.call_method(
                            builder.use("tokens"),
                            "s",
                            library.call(
                                "to_sql_type",
                                builder.field(library.accessor(builder.use("field"), "type"), "type", "type", "type"),
                            ),
                        ),
                        library.if_(
                            library.not_(builder.field(library.accessor(builder.use("field"), "type"), "type", "opt")),
                            library.call_method(builder.use("tokens"), "s", library.string("not null")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "rowid_alias",
                library.match(
                    find(
                        library,
                        library.accessor(definition, "fields"),
                        lambda field: library.accessor(field, "key"),
                        library.string("rowid"),
                        "field",
                    ),
                    "rowid_field",
                    [
                        (
                            "some",
                            library.not_(
                                library.equal(
                                    library.accessor(builder.use("rowid_field"), "id"), library.string("rowid")
                                )
                            ),
                        ),
                        ("none", library.false()),
                    ],
                ),
            ),
            library.each(
                library.accessor(node, "constraints"),
                "constraint",
                builder.module_builder.labeled(
                    "constraint_iteration",
                    builder.sequence(
                        builder.match_of(
                            library.accessor(builder.use("constraint"), "type"),
                            "primary_key",
                            builder.sequence(),
                            (
                                "primary_key",
                                library.if_(
                                    library.and_(
                                        library.equal(
                                            library.length(builder.field(builder.use("primary_key"), "fields")),
                                            library.int_(1),
                                        ),
                                        library.equal(
                                            library.get(
                                                builder.field(builder.use("primary_key"), "fields"), library.int_(0)
                                            ),
                                            library.string("rowid"),
                                        ),
                                        builder.use("rowid_alias"),
                                    ),
                                    builder.module_builder.return_label("constraint_iteration"),
                                ),
                            ),
                        ),
                        library.if_(
                            library.not_(library.cell_value("first")),
                            library.call_method(builder.use("tokens"), "s", library.string(",")),
                        ),
                        library.cell_set("first", library.false()),
                        builder.match_of(
                            library.accessor(builder.use("constraint"), "type"),
                            "constraint_type",
                            None,
                            (
                                "primary_key",
                                builder.sequence(
                                    library.call_method(builder.use("tokens"), "s", library.string("primary key (")),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("tokens"),
                                        builder.field(builder.use("constraint_type"), "fields"),
                                        "primary_field",
                                        lambda key: library.accessor(field_of(definition, key), "id"),
                                    ),
                                    library.call_method(builder.use("tokens"), "s", library.string(")")),
                                ),
                            ),
                            (
                                "foreign_key",
                                builder.sequence(
                                    library.call_method(builder.use("tokens"), "s", library.string("foreign key (")),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("tokens"),
                                        builder.field(builder.use("constraint_type"), "fields"),
                                        "local_field",
                                        lambda pair: library.accessor(
                                            field_of(definition, library.tuple_element(pair, 0)), "id"
                                        ),
                                    ),
                                    library.call_method(builder.use("tokens"), "s", library.string(") references")),
                                    library.call_method(
                                        builder.use("tokens"),
                                        "id",
                                        builder.call_method(
                                            context_field("table_sql_names"),
                                            "get",
                                            builder.field(builder.use("constraint_type"), "remote_table"),
                                        ),
                                    ),
                                    library.call_method(builder.use("tokens"), "s", library.string("(")),
                                    builder.let(
                                        "remote_table",
                                        table_of(
                                            context_field("version"),
                                            builder.field(builder.use("constraint_type"), "remote_table"),
                                        ),
                                    ),
                                    migrate_common.comma_identifiers(
                                        library,
                                        builder.use("tokens"),
                                        builder.field(builder.use("constraint_type"), "fields"),
                                        "remote_field",
                                        lambda pair: library.accessor(
                                            field_of(builder.use("remote_table"), library.tuple_element(pair, 1)), "id"
                                        ),
                                    ),
                                    library.call_method(builder.use("tokens"), "s", library.string(")")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.call_method(builder.use("tokens"), "s", library.string(")")),
            push_statement(builder.use("tokens")),
            library.each(
                library.accessor(node, "indices"),
                "index",
                builder.let("index_tokens", new_tokens()),
                library.call_method(builder.use("index_tokens"), "s", library.string("create")),
                library.if_(
                    library.accessor(builder.use("index"), "unique"),
                    library.call_method(builder.use("index_tokens"), "s", library.string("unique")),
                ),
                library.call_method(builder.use("index_tokens"), "s", library.string("index")),
                library.call_method(builder.use("index_tokens"), "id", library.accessor(builder.use("index"), "id")),
                library.call_method(builder.use("index_tokens"), "s", library.string("on")),
                library.call_method(builder.use("index_tokens"), "id", library.accessor(definition, "id")),
                library.call_method(builder.use("index_tokens"), "s", library.string("(")),
                migrate_common.comma_identifiers(
                    library,
                    builder.use("index_tokens"),
                    library.accessor(builder.use("index"), "fields"),
                    "index_field",
                    lambda key: library.accessor(field_of(definition, key), "id"),
                ),
                library.call_method(builder.use("index_tokens"), "s", library.string(")")),
                push_statement(builder.use("index_tokens")),
            ),
        ]

    library.function("table_create", ("tup", "migrate_context", "node_table"), None, table_create)

    # ---- field

    def field_path():
        return library.new_list(
            "str",
            library.concatenate(
                builder.field(library.argument_element(1), "table_id"),
                ".",
                library.accessor(builder.field(library.argument_element(1), "def"), "id"),
            ),
        )

    def field_create():
        node = library.argument_element(1)
        definition = builder.field(node, "def")
        field_type = library.accessor(definition, "type")
        return [
            builder.let("path", field_path()),
            library.if_(
                library.is_tag(builder.field(field_type, "type", "type", "type"), ["auto"]),
                library.call_method(
                    context_field("errs"),
                    "err",
                    builder.tuple(
                        builder.use("path"), library.string("Auto (serial) fields can't be added after table creation")
                    ),
                ),
            ),
            builder.let("tokens", new_tokens()),
            library.call_method(builder.use("tokens"), "s", library.string("alter table")),
            library.call_method(builder.use("tokens"), "id", builder.field(node, "table_id")),
            library.call_method(builder.use("tokens"), "s", library.string("add column")),
            library.call_method(builder.use("tokens"), "id", library.accessor(definition, "id")),
            library.call_method(
                builder.use("tokens"),
                "s",
                library.call("to_sql_type", builder.field(field_type, "type", "type", "type")),
            ),
            library.if_(
                library.not_(builder.field(field_type, "type", "opt")),
                builder.match_of(
                    builder.field(field_type, "migration_default"),
                    "migration_default",
                    None,
                    (
                        "some",
                        builder.sequence(
                            library.call_method(builder.use("tokens"), "s", library.string("not null default")),
                            library.call_method(builder.use("tokens"), "s", library.string("(")),
                            library.call_method(
                                builder.use("tokens"),
                                "s",
                                library.call(
                                    "migration_default_sql",
                                    builder.tuple(
                                        library.argument_element(0),
                                        builder.use("path"),
                                        builder.field(node, "table_id"),
                                        definition,
                                        builder.use("migration_default"),
                                    ),
                                ),
                            ),
                            library.call_method(builder.use("tokens"), "s", library.string(")")),
                        ),
                    ),
                    (
                        "none",
                        library.call_method(
                            context_field("errs"),
                            "err",
                            builder.tuple(builder.use("path"), library.string("New column missing default")),
                        ),
                    ),
                ),
            ),
            push_statement(builder.use("tokens")),
        ]

    library.function("field_create", ("tup", "migrate_context", "node_field"), None, field_create)

    # ---- index

    library.function(
        "index_create",
        ("tup", "migrate_context", "node_index"),
        None,
        lambda: [
            builder.let("definition", builder.field(library.argument_element(1), "def")),
            builder.let("tokens", new_tokens()),
            library.call_method(builder.use("tokens"), "s", library.string("create")),
            library.if_(
                library.accessor(builder.use("definition"), "unique"),
                library.call_method(builder.use("tokens"), "s", library.string("unique")),
            ),
            library.call_method(builder.use("tokens"), "s", library.string("index")),
            library.call_method(builder.use("tokens"), "id", library.accessor(builder.use("definition"), "id")),
            library.call_method(builder.use("tokens"), "s", library.string("on")),
            library.call_method(builder.use("tokens"), "id", builder.field(library.argument_element(1), "table_id")),
            library.call_method(builder.use("tokens"), "s", library.string("(")),
            builder.let(
                "table", table_of(context_field("version"), builder.field(library.argument_element(1), "table_id"))
            ),
            migrate_common.comma_identifiers(
                library,
                builder.use("tokens"),
                library.accessor(builder.use("definition"), "fields"),
                "index_field",
                lambda key: library.accessor(field_of(builder.use("table"), key), "id"),
            ),
            library.call_method(builder.use("tokens"), "s", library.string(")")),
            push_statement(builder.use("tokens")),
        ],
    )

    # ---- dispatch

    def constraint_error(verb):
        return library.call_method(
            context_field("errs"),
            "err",
            builder.tuple(
                library.new_list(
                    "str",
                    library.concatenate(
                        builder.field(builder.use("node"), "table_id"),
                        ".",
                        library.accessor(builder.field(builder.use("node"), "def"), "id"),
                    ),
                ),
                library.string(
                    "Sqlite can't "
                    + verb
                    + " or change constraints on an existing table. Instead create a new table with the desired"
                    " constraints, copy the data over in the `migrate` callback, then drop the old table in a later"
                    " version."
                ),
            ),
        )

    library.function(
        "node_create",
        ("tup", "migrate_context", "node"),
        None,
        lambda: [
            library.match(
                library.argument_element(1),
                "node",
                [
                    (
                        "table",
                        library.call("table_create", builder.tuple(library.argument_element(0), builder.use("node"))),
                    ),
                    (
                        "field",
                        library.call("field_create", builder.tuple(library.argument_element(0), builder.use("node"))),
                    ),
                    (
                        "index",
                        library.call("index_create", builder.tuple(library.argument_element(0), builder.use("node"))),
                    ),
                    ("constraint", constraint_error("add")),
                ],
            )
        ],
    )
    library.function(
        "node_delete",
        ("tup", "migrate_context", "node"),
        None,
        lambda: [
            library.match(
                library.argument_element(1),
                "node",
                [
                    (
                        "table",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "drop table",
                            ("id", library.accessor(library.accessor(builder.use("node"), "def"), "id")),
                        ),
                    ),
                    (
                        "field",
                        library.if_(
                            library.not_(
                                library.equal(
                                    library.accessor(builder.field(builder.use("node"), "def"), "id"),
                                    library.string("rowid"),
                                )
                            ),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter table",
                                ("id", builder.field(builder.use("node"), "table_id")),
                                "drop column",
                                ("id", library.accessor(builder.field(builder.use("node"), "def"), "id")),
                            ),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "drop index",
                            ("id", library.accessor(builder.field(builder.use("node"), "def"), "id")),
                        ),
                    ),
                    ("constraint", constraint_error("remove")),
                ],
            )
        ],
    )
    library.function(
        "node_update",
        ("tup", "migrate_context", "node", "node"),
        None,
        lambda: [
            library.match(
                library.argument_element(1),
                "new_node",
                [
                    (
                        "table",
                        library.match(
                            library.argument_element(2),
                            "old_node",
                            [
                                (
                                    "table",
                                    library.if_(
                                        library.not_(
                                            library.equal(
                                                library.accessor(
                                                    library.accessor(builder.use("old_node"), "def"), "id"
                                                ),
                                                library.accessor(
                                                    library.accessor(builder.use("new_node"), "def"), "id"
                                                ),
                                            )
                                        ),
                                        migrate_common.statement(
                                            library,
                                            push_statement,
                                            "alter table",
                                            (
                                                "id",
                                                library.accessor(
                                                    library.accessor(builder.use("old_node"), "def"), "id"
                                                ),
                                            ),
                                            "rename to",
                                            (
                                                "id",
                                                library.accessor(
                                                    library.accessor(builder.use("new_node"), "def"), "id"
                                                ),
                                            ),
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
                            library.argument_element(2),
                            "old_node",
                            [
                                (
                                    "field",
                                    library.if_(
                                        library.not_(
                                            library.equal(
                                                library.accessor(builder.field(builder.use("new_node"), "def"), "id"),
                                                library.accessor(builder.field(builder.use("old_node"), "def"), "id"),
                                            )
                                        ),
                                        migrate_common.statement(
                                            library,
                                            push_statement,
                                            "alter table",
                                            ("id", builder.field(builder.use("new_node"), "table_id")),
                                            "rename column",
                                            (
                                                "id",
                                                library.accessor(builder.field(builder.use("old_node"), "def"), "id"),
                                            ),
                                            "to",
                                            (
                                                "id",
                                                library.accessor(builder.field(builder.use("new_node"), "def"), "id"),
                                            ),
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
                            library.not_(library.is_tag(library.argument_element(2), ["index"])),
                            library.panic("update across node kinds"),
                        ),
                    ),
                    (
                        "constraint",
                        library.if_(
                            library.not_(library.is_tag(library.argument_element(2), ["constraint"])),
                            library.panic("update across node kinds"),
                        ),
                    ),
                ],
            )
        ],
    )

    library.function(
        "node_apply",
        ("tup", "migrate_context", ("list", "op")),
        None,
        lambda: [
            library.if_else(
                library.equal(library.length(library.argument_element(1)), library.int_(1)),
                [
                    library.match(
                        library.get(library.argument_element(1), library.int_(0)),
                        "operation",
                        [
                            (
                                "create",
                                library.call(
                                    "node_create", builder.tuple(library.argument_element(0), builder.use("operation"))
                                ),
                            ),
                            (
                                "delete",
                                library.call(
                                    "node_delete", builder.tuple(library.argument_element(0), builder.use("operation"))
                                ),
                            ),
                            (
                                "update",
                                library.call(
                                    "node_update",
                                    builder.tuple(
                                        library.argument_element(0),
                                        builder.field(builder.use("operation"), "new"),
                                        builder.field(builder.use("operation"), "old"),
                                    ),
                                ),
                            ),
                        ],
                    )
                ],
                [
                    builder.let("parts", library.new_list("str")),
                    library.each(
                        library.argument_element(1),
                        "operation",
                        library.push(
                            builder.use("parts"),
                            library.match(
                                builder.use("operation"),
                                "payload",
                                [
                                    (
                                        "create",
                                        library.concatenate(
                                            "create ", migrate_common.describe(library, builder.use("payload"))
                                        ),
                                    ),
                                    (
                                        "delete",
                                        library.concatenate(
                                            "delete ", migrate_common.describe(library, builder.use("payload"))
                                        ),
                                    ),
                                    (
                                        "update",
                                        library.concatenate(
                                            "update ",
                                            migrate_common.describe(
                                                library, builder.field(builder.use("payload"), "new")
                                            ),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                    ),
                    library.call_method(
                        context_field("errs"),
                        "err",
                        builder.tuple(
                            library.new_list("str"),
                            library.concatenate(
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

    library.function(
        "strings_equal",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                library.if_(
                    library.not_(
                        library.equal(
                            library.get(library.argument_element(0), builder.use("i")),
                            library.get(library.argument_element(1), builder.use("i")),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    library.function(
        "pairs_equal",
        ("tup", ("list", ("tup", "str", "str")), ("list", ("tup", "str", "str"))),
        "bool",
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.length(library.argument_element(0)), library.length(library.argument_element(1))
                    )
                ),
                library.return_value(library.false()),
            ),
            library.range_(
                library.length(library.argument_element(0)),
                "i",
                builder.let("left", library.get(library.argument_element(0), builder.use("i"))),
                builder.let("right", library.get(library.argument_element(1), builder.use("i"))),
                library.if_(
                    library.not_(
                        library.and_(
                            library.equal(
                                library.tuple_element(builder.use("left"), 0),
                                library.tuple_element(builder.use("right"), 0),
                            ),
                            library.equal(
                                library.tuple_element(builder.use("left"), 1),
                                library.tuple_element(builder.use("right"), 1),
                            ),
                        )
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    library.function(
        "constraint_type_equal",
        ("tup", "constraint_type", "constraint_type"),
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "left",
                    [
                        (
                            "primary_key",
                            library.match(
                                library.argument_element(1),
                                "right",
                                [
                                    (
                                        "primary_key",
                                        strings_equal(
                                            builder.field(builder.use("left"), "fields"),
                                            builder.field(builder.use("right"), "fields"),
                                        ),
                                    )
                                ],
                                library.false(),
                            ),
                        ),
                        (
                            "foreign_key",
                            library.match(
                                library.argument_element(1),
                                "right",
                                [
                                    (
                                        "foreign_key",
                                        library.and_(
                                            library.equal(
                                                builder.field(builder.use("left"), "remote_table"),
                                                builder.field(builder.use("right"), "remote_table"),
                                            ),
                                            library.call(
                                                "pairs_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left"), "fields"),
                                                    builder.field(builder.use("right"), "fields"),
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
        return builder.call_method(library.argument_element(2), "has", graph_id(library, GRAPH_ID_TABLE, table_id))

    def comparison(tag):
        return library.variant("comparison", tag)

    def same_kind(kind, body):
        return library.match(
            library.argument_element(1), "old_node", [(kind, body)], library.panic("compare across node kinds")
        )

    library.function(
        "node_compare",
        ("tup", "node", "node", ("map", "str", "int_box")),
        "comparison",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "new_node",
                    [
                        (
                            "table",
                            same_kind(
                                "table",
                                library.if_value(
                                    library.not_(
                                        library.equal(
                                            library.accessor(library.accessor(builder.use("old_node"), "def"), "id"),
                                            library.accessor(library.accessor(builder.use("new_node"), "def"), "id"),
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
                                        "new_type",
                                        builder.field(
                                            library.accessor(builder.field(builder.use("new_node"), "def"), "type"),
                                            "type",
                                        ),
                                    ),
                                    builder.let(
                                        "old_type",
                                        builder.field(
                                            library.accessor(builder.field(builder.use("old_node"), "def"), "type"),
                                            "type",
                                        ),
                                    ),
                                    library.if_value(
                                        created_table(builder.field(builder.use("new_node"), "table_id")),
                                        comparison("recreate"),
                                        library.if_value(
                                            library.or_(
                                                library.not_(
                                                    library.equal(
                                                        builder.field(builder.use("new_type"), "opt"),
                                                        builder.field(builder.use("old_type"), "opt"),
                                                    )
                                                ),
                                                library.not_(
                                                    library.call(
                                                        "primitive_equal",
                                                        builder.tuple(
                                                            builder.field(builder.use("new_type"), "type", "type"),
                                                            builder.field(builder.use("old_type"), "type", "type"),
                                                        ),
                                                    )
                                                ),
                                            ),
                                            comparison("recreate"),
                                            library.if_value(
                                                library.or_(
                                                    library.not_(
                                                        library.equal(
                                                            library.accessor(
                                                                builder.field(builder.use("new_node"), "def"), "id"
                                                            ),
                                                            library.accessor(
                                                                builder.field(builder.use("old_node"), "def"), "id"
                                                            ),
                                                        )
                                                    ),
                                                    library.not_(
                                                        library.equal(
                                                            builder.field(builder.use("new_node"), "table_id"),
                                                            builder.field(builder.use("old_node"), "table_id"),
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
                                library.if_value(
                                    library.or_(
                                        created_table(builder.field(builder.use("new_node"), "table_id")),
                                        library.not_(
                                            library.equal(
                                                library.accessor(builder.field(builder.use("new_node"), "def"), "id"),
                                                library.accessor(builder.field(builder.use("old_node"), "def"), "id"),
                                            )
                                        ),
                                        library.not_(
                                            library.equal(
                                                library.accessor(
                                                    builder.field(builder.use("new_node"), "def"), "unique"
                                                ),
                                                library.accessor(
                                                    builder.field(builder.use("old_node"), "def"), "unique"
                                                ),
                                            )
                                        ),
                                        library.not_(
                                            strings_equal(
                                                builder.field(builder.use("new_node"), "fields_old_ids"),
                                                library.accessor(
                                                    builder.field(builder.use("old_node"), "def"), "fields"
                                                ),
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
                                library.if_value(
                                    library.or_(
                                        created_table(builder.field(builder.use("new_node"), "table_id")),
                                        library.not_(
                                            library.call(
                                                "constraint_type_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("new_node"), "type_old_ids"),
                                                    library.accessor(
                                                        builder.field(builder.use("old_node"), "def"), "type"
                                                    ),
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
        return library.equal(builder.field(payload, "table_id"), library.accessor(builder.use("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra):
            return (
                kind,
                library.if_value(
                    same_table(builder.use("child")),
                    library.block_value(*extra, library.none("node")),
                    library.some("node", library.argument_element(1)),
                ),
            )

        cases = [
            absorb("field", []),
            absorb(
                "constraint",
                (
                    [
                        library.call_method(
                            builder.use("root"), "put_constraint", builder.field(builder.use("child"), "def")
                        )
                    ]
                    if create
                    else []
                ),
            ),
            absorb(
                "index",
                (
                    [library.call_method(builder.use("root"), "put_index", builder.field(builder.use("child"), "def"))]
                    if create
                    else []
                ),
            ),
            ("table", library.some("node", library.argument_element(1))),
        ]
        return [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "root",
                    [("table", library.match(library.argument_element(1), "child", cases))],
                    library.some("node", library.argument_element(1)),
                )
            )
        ]

    library.function("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    library.function("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))
    library.function(
        "node_names",
        ("tup", "node", "bool"),
        ("list", "str"),
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "node",
                    [
                        (
                            "table",
                            library.new_list(
                                "str",
                                library.concatenate(
                                    "t", SEPARATOR, library.accessor(library.accessor(builder.use("node"), "def"), "id")
                                ),
                            ),
                        ),
                        (
                            "field",
                            library.new_list(
                                "str",
                                library.concatenate(
                                    "c",
                                    SEPARATOR,
                                    library.if_value(
                                        library.argument_element(1),
                                        builder.field(builder.use("node"), "table_id"),
                                        library.option_or(
                                            builder.field(builder.use("node"), "table_renamed_from"),
                                            "table_renamed_from",
                                            builder.field(builder.use("node"), "table_id"),
                                        ),
                                    ),
                                    SEPARATOR,
                                    library.accessor(builder.field(builder.use("node"), "def"), "id"),
                                ),
                            ),
                        ),
                        ("constraint", library.new_list("str")),
                        (
                            "index",
                            library.new_list(
                                "str",
                                library.concatenate(
                                    "i", SEPARATOR, library.accessor(builder.field(builder.use("node"), "def"), "id")
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_INDEX

    library.function(
        "node_renamed_from",
        "node",
        ("opt", "str"),
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"),
                    "node",
                    [
                        (
                            "table",
                            library.match(
                                library.accessor(library.accessor(builder.use("node"), "def"), "renamed_from"),
                                "renamed_from",
                                [
                                    (
                                        "some",
                                        library.some(
                                            "str", graph_id(library, GRAPH_ID_TABLE, builder.use("renamed_from"))
                                        ),
                                    ),
                                    ("none", library.none("str")),
                                ],
                            ),
                        ),
                        ("field", migrate_common.child_renamed(library, builder.use("node"), GRAPH_ID_FIELD)),
                        ("constraint", migrate_common.child_renamed(library, builder.use("node"), GRAPH_ID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(library, builder.use("node"), GRAPH_ID_INDEX)),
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

    library.function(
        "migrate",
        ("list", ("tup", "long", "version")),
        "migration_res",
        lambda: [
            library.if_(
                library.equal(library.length(builder.use("arg")), library.int_(0)),
                library.return_value(error_one(library.string("No versions provided"))),
            ),
            builder.let("seen", library.new_list("long")),
            library.each(
                builder.use("arg"),
                "version_pair",
                library.each(
                    builder.use("seen"),
                    "seen_version",
                    library.if_(
                        library.equal(
                            builder.use("seen_version"), library.tuple_element(builder.use("version_pair"), 0)
                        ),
                        library.return_value(
                            error_one(
                                library.concatenate(
                                    "Version ",
                                    library.to_string(library.tuple_element(builder.use("version_pair"), 0)),
                                    " was provided multiple times",
                                )
                            )
                        ),
                    ),
                ),
                library.push(builder.use("seen"), library.tuple_element(builder.use("version_pair"), 0)),
                library.if_(
                    library.not_(library.accessor(library.tuple_element(builder.use("version_pair"), 1), "built")),
                    library.panic(
                        "Version ",
                        library.to_string(library.tuple_element(builder.use("version_pair"), 0)),
                        " was not built",
                    ),
                ),
            ),
            builder.let("errs", library.call("errs_new")),
            builder.let("versions", library.new_list("migration_version")),
            library.cell("previous_version", library.none("version")),
            library.cell("previous_version_number", library.none("long")),
            library.each(
                builder.use("arg"),
                "version_pair",
                builder.let("version_number", library.tuple_element(builder.use("version_pair"), 0)),
                builder.let("version", library.tuple_element(builder.use("version_pair"), 1)),
                builder.let(
                    "path",
                    library.new_list(
                        "str", library.concatenate("Migration to ", library.to_string(builder.use("version_number")))
                    ),
                ),
                builder.match_of(
                    library.cell_value("previous_version_number"),
                    "previous_number",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.not_(
                                library.equal(
                                    builder.use("version_number"),
                                    library.add(builder.use("previous_number"), library.long(1)),
                                )
                            ),
                            library.call_method(
                                builder.use("errs"),
                                "err",
                                builder.tuple(
                                    builder.use("path"),
                                    library.concatenate(
                                        "Version numbers are not consecutive (",
                                        library.to_string(builder.use("previous_number")),
                                        " to ",
                                        library.to_string(builder.use("version_number")),
                                        ") - was an intermediate version deleted?",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("names", library.new_map("str", "str")),
                library.each(
                    library.accessor(builder.use("version"), "tables"),
                    "table",
                    builder.call_method(
                        builder.use("names"),
                        "put",
                        builder.tuple(
                            library.accessor(builder.use("table"), "id"), library.accessor(builder.use("table"), "id")
                        ),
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
                    "previous_nodes",
                    library.match(
                        library.cell_value("previous_version"),
                        "previous",
                        [
                            (
                                "some",
                                library.some(
                                    ("list", "graph_entry"), library.call("to_migrate_nodes", builder.use("previous"))
                                ),
                            ),
                            ("none", library.none(("list", "graph_entry"))),
                        ],
                    ),
                ),
                library.call(
                    "migrate_graph",
                    builder.tuple(builder.use("state"), builder.use("previous_nodes"), builder.use("current")),
                ),
                library.push(
                    builder.use("versions"),
                    library.make_record(
                        "migration_version",
                        entry("version", builder.use("version_number")),
                        entry("statements", library.accessor(builder.use("state"), "statements")),
                    ),
                ),
                library.cell_set("previous_version", library.some("version", builder.use("version"))),
                library.cell_set("previous_version_number", library.some("long", builder.use("version_number"))),
            ),
            library.if_(
                library.less(library.int_(0), library.length(library.accessor(builder.use("errs"), "messages"))),
                library.return_value(
                    library.variant("migration_res", "err", library.accessor(builder.use("errs"), "messages"))
                ),
            ),
            library.return_value(
                library.variant(
                    "migration_res",
                    "ok",
                    library.make_record(
                        "migration",
                        entry(
                            "initialize",
                            library.new_list(
                                "str",
                                library.string(
                                    "create table if not exists __good_version (rid int primary key, version bigint not"
                                    " null, lock int not null);"
                                ),
                                library.string(
                                    "insert into __good_version (rid, version, lock) values (0, -1, 0) on conflict do"
                                    " nothing;"
                                ),
                            ),
                        ),
                        entry("get_version", library.string("select version from __good_version where rid = 0")),
                        entry("set_version", library.string("update __good_version set version = ?")),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
