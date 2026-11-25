"""good_ormning_pg.atz, migration part: the node operations of `pg/graph/*.rs` and `migrate`, the migration half of
the crate's `generate` (good-ormning's `pg/mod.rs`)."""

from ..source_builder import entry
from . import migrate_common
from .common import find
from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_FIELD, GRAPH_ID_INDEX, GRAPH_ID_TABLE, SEPARATOR, graph_id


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

    def tokens_push(tokens, piece):
        return library.call_method(tokens, "s", library.string(piece) if isinstance(piece, str) else piece)

    def tokens_push_identifier(tokens, identifier):
        return library.call_method(tokens, "id", identifier)

    def constraint_body(tokens, constraint_type, local_of, remote_of):
        """`primary key ( .. )` / `foreign key ( .. ) references "remote" ( .. )` into the tokens `tokens`;
        `local_of(key)` the SQL name of a field of the constraint's table, `remote_of(remote_table, key)` of the remote
        one."""
        return builder.match_of(
            constraint_type,
            "constraint_type",
            None,
            (
                "primary_key",
                builder.sequence(
                    tokens_push(tokens, "primary key ("),
                    migrate_common.comma_identifiers(
                        library,
                        tokens,
                        builder.field(builder.use("constraint_type"), "fields"),
                        "primary_key_field",
                        local_of,
                    ),
                    tokens_push(tokens, ")"),
                ),
            ),
            (
                "foreign_key",
                builder.sequence(
                    tokens_push(tokens, "foreign key ("),
                    migrate_common.comma_identifiers(
                        library,
                        tokens,
                        builder.field(builder.use("constraint_type"), "fields"),
                        "local_field_pair",
                        lambda pair: local_of(library.tuple_element(pair, 0)),
                    ),
                    tokens_push(tokens, ") references"),
                    tokens_push_identifier(
                        tokens,
                        builder.call_method(
                            context_field("table_sql_names"),
                            "get",
                            builder.field(builder.use("constraint_type"), "remote_table"),
                        ),
                    ),
                    tokens_push(tokens, "("),
                    builder.let(
                        "remote",
                        table_of(
                            context_field("version"), builder.field(builder.use("constraint_type"), "remote_table")
                        ),
                    ),
                    migrate_common.comma_identifiers(
                        library,
                        tokens,
                        builder.field(builder.use("constraint_type"), "fields"),
                        "remote_field_pair",
                        lambda pair: remote_of(builder.use("remote"), library.tuple_element(pair, 1)),
                    ),
                    tokens_push(tokens, ")"),
                ),
            ),
        )

    def remote_elsewhere(constraint_type, table_id):
        """Whether the constraint type is a foreign key to a table other than `table_id`."""
        return library.match(
            constraint_type,
            "foreign_key",
            [
                (
                    "foreign_key",
                    library.not_(library.equal(builder.field(builder.use("foreign_key"), "remote_table"), table_id)),
                )
            ],
            library.false(),
        )

    # ---- table

    def table_create():
        node = library.argument_element(1)
        definition = library.accessor(node, "def")
        return [
            builder.let("tokens", new_tokens()),
            tokens_push(builder.use("tokens"), "create table"),
            tokens_push_identifier(builder.use("tokens"), library.accessor(definition, "id")),
            tokens_push(builder.use("tokens"), "("),
            library.cell("first", library.true()),
            library.each(
                library.accessor(definition, "fields"),
                "field",
                library.if_(library.not_(library.cell_value("first")), tokens_push(builder.use("tokens"), ",")),
                library.cell_set("first", library.false()),
                tokens_push_identifier(builder.use("tokens"), library.accessor(builder.use("field"), "id")),
                tokens_push(
                    builder.use("tokens"),
                    library.call(
                        "to_sql_type",
                        builder.field(library.accessor(builder.use("field"), "type"), "type", "type", "type"),
                    ),
                ),
                library.if_(
                    library.not_(builder.field(library.accessor(builder.use("field"), "type"), "type", "opt")),
                    tokens_push(builder.use("tokens"), "not null"),
                ),
            ),
            library.each(
                library.accessor(node, "constraints"),
                "constraint",
                # Foreign keys to other tables are added separately, after the remote table is created
                library.if_(
                    library.not_(
                        remote_elsewhere(
                            library.accessor(builder.use("constraint"), "type"), library.accessor(node, "table_id")
                        )
                    ),
                    library.if_(library.not_(library.cell_value("first")), tokens_push(builder.use("tokens"), ",")),
                    library.cell_set("first", library.false()),
                    tokens_push(builder.use("tokens"), "constraint"),
                    tokens_push_identifier(builder.use("tokens"), library.accessor(builder.use("constraint"), "id")),
                    constraint_body(
                        builder.use("tokens"),
                        library.accessor(builder.use("constraint"), "type"),
                        lambda key: library.accessor(field_of(definition, key), "id"),
                        lambda remote_table, key: library.accessor(field_of(remote_table, key), "id"),
                    ),
                ),
            ),
            tokens_push(builder.use("tokens"), ")"),
            push_statement(builder.use("tokens")),
            library.each(
                library.accessor(node, "indices"),
                "index",
                builder.let("index_tokens", new_tokens()),
                tokens_push(builder.use("index_tokens"), "create"),
                library.if_(
                    library.accessor(builder.use("index"), "unique"), tokens_push(builder.use("index_tokens"), "unique")
                ),
                tokens_push(builder.use("index_tokens"), "index"),
                tokens_push_identifier(builder.use("index_tokens"), library.accessor(builder.use("index"), "id")),
                tokens_push(builder.use("index_tokens"), "on"),
                tokens_push_identifier(builder.use("index_tokens"), library.accessor(definition, "id")),
                tokens_push(builder.use("index_tokens"), "("),
                migrate_common.comma_identifiers(
                    library,
                    builder.use("index_tokens"),
                    library.accessor(builder.use("index"), "fields"),
                    "index_field",
                    lambda key: library.accessor(field_of(definition, key), "id"),
                ),
                tokens_push(builder.use("index_tokens"), ")"),
                push_statement(builder.use("index_tokens")),
            ),
        ]

    library.function("table_create", ("tup", "migrate_context", "node_table"), None, table_create)

    # ---- field

    def field_create():
        node = library.argument_element(1)
        definition = builder.field(node, "def")
        field_type = library.accessor(definition, "type")
        return [
            builder.let(
                "path",
                library.new_list(
                    "str", library.concatenate(builder.field(node, "table_id"), ".", library.accessor(definition, "id"))
                ),
            ),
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
            tokens_push(builder.use("tokens"), "alter table"),
            tokens_push_identifier(builder.use("tokens"), builder.field(node, "table_id")),
            tokens_push(builder.use("tokens"), "add column"),
            tokens_push_identifier(builder.use("tokens"), library.accessor(definition, "id")),
            tokens_push(
                builder.use("tokens"), library.call("to_sql_type", builder.field(field_type, "type", "type", "type"))
            ),
            library.if_(
                library.not_(builder.field(field_type, "type", "opt")),
                builder.match_of(
                    builder.field(field_type, "migration_default"),
                    "default_value",
                    None,
                    (
                        "some",
                        builder.sequence(
                            tokens_push(builder.use("tokens"), "not null default"),
                            tokens_push(
                                builder.use("tokens"),
                                library.call(
                                    "migration_default_sql",
                                    builder.tuple(
                                        library.argument_element(0),
                                        builder.use("path"),
                                        builder.field(node, "table_id"),
                                        definition,
                                        builder.use("default_value"),
                                    ),
                                ),
                            ),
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
            library.if_(
                library.and_(
                    library.not_(builder.field(field_type, "type", "opt")),
                    library.is_some(builder.field(field_type, "migration_default")),
                ),
                migrate_common.statement(
                    library,
                    push_statement,
                    "alter table",
                    ("id", builder.field(node, "table_id")),
                    "alter column",
                    ("id", library.accessor(definition, "id")),
                    "drop default",
                ),
            ),
        ]

    library.function("field_create", ("tup", "migrate_context", "node_field"), None, field_create)

    def field_update():
        node, old_node = library.argument_element(1), library.argument_element(2)
        table_id = builder.field(node, "table_id")
        field_id = library.accessor(builder.field(node, "def"), "id")
        type_ = builder.field(library.accessor(builder.field(node, "def"), "type"), "type")
        old_type = builder.field(library.accessor(builder.field(old_node, "def"), "type"), "type")
        return [
            library.if_(
                library.not_(library.equal(field_id, library.accessor(builder.field(old_node, "def"), "id"))),
                migrate_common.statement(
                    library,
                    push_statement,
                    "alter table",
                    ("id", table_id),
                    "rename column",
                    ("id", library.accessor(builder.field(old_node, "def"), "id")),
                    "to",
                    ("id", field_id),
                ),
            ),
            library.if_else(
                library.and_(builder.field(type_, "opt"), library.not_(builder.field(old_type, "opt"))),
                [
                    migrate_common.statement(
                        library,
                        push_statement,
                        "alter table",
                        ("id", table_id),
                        "alter column",
                        ("id", field_id),
                        "drop not null",
                    )
                ],
                [
                    library.if_(
                        library.and_(library.not_(builder.field(type_, "opt")), builder.field(old_type, "opt")),
                        migrate_common.statement(
                            library,
                            push_statement,
                            "alter table",
                            ("id", table_id),
                            "alter column",
                            ("id", field_id),
                            "set not null",
                        ),
                    )
                ],
            ),
            library.if_(
                library.not_(
                    library.call(
                        "primitive_equal",
                        builder.tuple(builder.field(type_, "type", "type"), builder.field(old_type, "type", "type")),
                    )
                ),
                migrate_common.statement(
                    library,
                    push_statement,
                    "alter table",
                    ("id", table_id),
                    "alter column",
                    ("id", field_id),
                    "set type",
                    ("s", library.call("to_sql_type", builder.field(type_, "type", "type"))),
                ),
            ),
        ]

    library.function("field_update", ("tup", "migrate_context", "node_field", "node_field"), None, field_update)

    # ---- index

    library.function(
        "index_create",
        ("tup", "migrate_context", "node_index"),
        None,
        lambda: [
            builder.let("definition", builder.field(library.argument_element(1), "def")),
            builder.let("tokens", new_tokens()),
            tokens_push(builder.use("tokens"), "create"),
            library.if_(
                library.accessor(builder.use("definition"), "unique"), tokens_push(builder.use("tokens"), "unique")
            ),
            tokens_push(builder.use("tokens"), "index"),
            tokens_push_identifier(builder.use("tokens"), library.accessor(builder.use("definition"), "id")),
            tokens_push(builder.use("tokens"), "on"),
            tokens_push_identifier(builder.use("tokens"), builder.field(library.argument_element(1), "table_id")),
            tokens_push(builder.use("tokens"), "("),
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
            tokens_push(builder.use("tokens"), ")"),
            push_statement(builder.use("tokens")),
        ],
    )

    # ---- constraint

    library.function(
        "constraint_create",
        ("tup", "migrate_context", "node_constraint"),
        None,
        lambda: [
            builder.let(
                "table", table_of(context_field("version"), builder.field(library.argument_element(1), "table_id"))
            ),
            builder.let("tokens", new_tokens()),
            tokens_push(builder.use("tokens"), "alter table"),
            tokens_push_identifier(builder.use("tokens"), builder.field(library.argument_element(1), "table_id")),
            tokens_push(builder.use("tokens"), "add constraint"),
            tokens_push_identifier(
                builder.use("tokens"), library.accessor(builder.field(library.argument_element(1), "def"), "id")
            ),
            constraint_body(
                builder.use("tokens"),
                library.accessor(builder.field(library.argument_element(1), "def"), "type"),
                lambda key: library.accessor(field_of(builder.use("table"), key), "id"),
                lambda remote_table, key: library.accessor(field_of(remote_table, key), "id"),
            ),
            push_statement(builder.use("tokens")),
        ],
    )

    # ---- dispatch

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
                    (
                        "constraint",
                        library.call(
                            "constraint_create", builder.tuple(library.argument_element(0), builder.use("node"))
                        ),
                    ),
                ],
            )
        ],
    )

    def node_id(node):
        return library.accessor(builder.field(node, "def"), "id")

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
                        migrate_common.statement(
                            library,
                            push_statement,
                            "alter table",
                            ("id", builder.field(builder.use("node"), "table_id")),
                            "drop column",
                            ("id", node_id(builder.use("node"))),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.statement(
                            library, push_statement, "drop index", ("id", node_id(builder.use("node")))
                        ),
                    ),
                    (
                        "constraint",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "alter table",
                            ("id", builder.field(builder.use("node"), "table_id")),
                            "drop constraint",
                            ("id", node_id(builder.use("node"))),
                        ),
                    ),
                ],
            )
        ],
    )

    def update_case(kind, body):
        return (
            kind,
            library.match(
                library.argument_element(2), "old_node", [(kind, body)], library.panic("update across node kinds")
            ),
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
                    update_case(
                        "table",
                        library.if_(
                            library.not_(
                                library.equal(
                                    library.accessor(library.accessor(builder.use("old_node"), "def"), "id"),
                                    library.accessor(library.accessor(builder.use("new_node"), "def"), "id"),
                                )
                            ),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter table",
                                ("id", library.accessor(library.accessor(builder.use("old_node"), "def"), "id")),
                                "rename to",
                                ("id", library.accessor(library.accessor(builder.use("new_node"), "def"), "id")),
                            ),
                        ),
                    ),
                    update_case(
                        "field",
                        library.call(
                            "field_update",
                            builder.tuple(
                                library.argument_element(0), builder.use("new_node"), builder.use("old_node")
                            ),
                        ),
                    ),
                    update_case(
                        "index",
                        library.if_(
                            library.not_(
                                library.equal(node_id(builder.use("new_node")), node_id(builder.use("old_node")))
                            ),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter index",
                                ("id", node_id(builder.use("old_node"))),
                                "rename to",
                                ("id", node_id(builder.use("new_node"))),
                            ),
                        ),
                    ),
                    update_case(
                        "constraint",
                        library.if_(
                            library.not_(
                                library.equal(node_id(builder.use("new_node")), node_id(builder.use("old_node")))
                            ),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter table",
                                ("id", builder.field(builder.use("new_node"), "table_id")),
                                "rename constraint",
                                ("id", node_id(builder.use("old_node"))),
                                "to",
                                ("id", node_id(builder.use("new_node"))),
                            ),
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
                        "change",
                        [
                            (
                                "create",
                                library.call(
                                    "node_create", builder.tuple(library.argument_element(0), builder.use("change"))
                                ),
                            ),
                            (
                                "delete",
                                library.call(
                                    "node_delete", builder.tuple(library.argument_element(0), builder.use("change"))
                                ),
                            ),
                            (
                                "update",
                                library.call(
                                    "node_update",
                                    builder.tuple(
                                        library.argument_element(0),
                                        builder.field(builder.use("change"), "new"),
                                        builder.field(builder.use("change"), "old"),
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
                                "change",
                                [
                                    (
                                        "create",
                                        library.concatenate(
                                            "create ", migrate_common.describe(library, builder.use("change"))
                                        ),
                                    ),
                                    (
                                        "delete",
                                        library.concatenate(
                                            "delete ", migrate_common.describe(library, builder.use("change"))
                                        ),
                                    ),
                                    (
                                        "update",
                                        library.concatenate(
                                            "update ",
                                            migrate_common.describe(
                                                library, builder.field(builder.use("change"), "new")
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
                builder.let("left_pair", library.get(library.argument_element(0), builder.use("i"))),
                builder.let("right_pair", library.get(library.argument_element(1), builder.use("i"))),
                library.if_(
                    library.not_(
                        library.and_(
                            library.equal(
                                library.tuple_element(builder.use("left_pair"), 0),
                                library.tuple_element(builder.use("right_pair"), 0),
                            ),
                            library.equal(
                                library.tuple_element(builder.use("left_pair"), 1),
                                library.tuple_element(builder.use("right_pair"), 1),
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
                    "left_constraint",
                    [
                        (
                            "primary_key",
                            library.match(
                                library.argument_element(1),
                                "right_constraint",
                                [
                                    (
                                        "primary_key",
                                        strings_equal(
                                            builder.field(builder.use("left_constraint"), "fields"),
                                            builder.field(builder.use("right_constraint"), "fields"),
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
                                "right_constraint",
                                [
                                    (
                                        "foreign_key",
                                        library.and_(
                                            library.equal(
                                                builder.field(builder.use("left_constraint"), "remote_table"),
                                                builder.field(builder.use("right_constraint"), "remote_table"),
                                            ),
                                            library.call(
                                                "pairs_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left_constraint"), "fields"),
                                                    builder.field(builder.use("right_constraint"), "fields"),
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

    def changed(left, right):
        return library.not_(library.equal(left, right))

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
                                    changed(
                                        library.accessor(library.accessor(builder.use("old_node"), "def"), "id"),
                                        library.accessor(library.accessor(builder.use("new_node"), "def"), "id"),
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
                                        "field_type",
                                        builder.field(
                                            library.accessor(builder.field(builder.use("new_node"), "def"), "type"),
                                            "type",
                                        ),
                                    ),
                                    builder.let(
                                        "old_field_type",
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
                                                changed(
                                                    library.accessor(
                                                        builder.field(builder.use("new_node"), "def"), "id"
                                                    ),
                                                    library.accessor(
                                                        builder.field(builder.use("old_node"), "def"), "id"
                                                    ),
                                                ),
                                                changed(
                                                    builder.field(builder.use("new_node"), "table_id"),
                                                    builder.field(builder.use("old_node"), "table_id"),
                                                ),
                                                changed(
                                                    builder.field(builder.use("field_type"), "opt"),
                                                    builder.field(builder.use("old_field_type"), "opt"),
                                                ),
                                                library.not_(
                                                    library.call(
                                                        "primitive_equal",
                                                        builder.tuple(
                                                            builder.field(builder.use("field_type"), "type", "type"),
                                                            builder.field(
                                                                builder.use("old_field_type"), "type", "type"
                                                            ),
                                                        ),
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
                        (
                            "index",
                            same_kind(
                                "index",
                                library.if_value(
                                    library.or_(
                                        created_table(builder.field(builder.use("new_node"), "table_id")),
                                        changed(
                                            library.accessor(builder.field(builder.use("new_node"), "def"), "unique"),
                                            library.accessor(builder.field(builder.use("old_node"), "def"), "unique"),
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
                                    library.if_value(
                                        changed(
                                            library.accessor(builder.field(builder.use("new_node"), "def"), "id"),
                                            library.accessor(builder.field(builder.use("old_node"), "def"), "id"),
                                        ),
                                        comparison("update"),
                                        comparison("do_nothing"),
                                    ),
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
                                        library.block_value(
                                            library.each(
                                                builder.field(builder.use("new_node"), "remote_keys"),
                                                "remote_key",
                                                library.if_(
                                                    builder.call_method(
                                                        library.argument_element(2), "has", builder.use("remote_key")
                                                    ),
                                                    library.return_value(comparison("recreate")),
                                                ),
                                            ),
                                            library.false(),
                                        ),
                                    ),
                                    comparison("recreate"),
                                    library.if_value(
                                        changed(
                                            library.accessor(builder.field(builder.use("new_node"), "def"), "id"),
                                            library.accessor(builder.field(builder.use("old_node"), "def"), "id"),
                                        ),
                                        comparison("update"),
                                        comparison("do_nothing"),
                                    ),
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
        def absorb(kind, extra, guard=None):
            condition = same_table(builder.use("child"))
            if guard is not None:
                condition = library.and_(condition, guard)
            return (
                kind,
                library.if_value(
                    condition,
                    library.block_value(*extra, library.none("node")),
                    library.some("node", library.argument_element(1)),
                ),
            )

        # Foreign keys to other tables are added (dropped) separately, after (before) the remote table is created
        # (dropped)
        own_constraint = library.not_(
            remote_elsewhere(
                library.accessor(builder.field(builder.use("child"), "def"), "type"),
                library.accessor(builder.use("root"), "table_id"),
            )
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
                own_constraint,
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

    def scope(node):
        return library.if_value(
            library.argument_element(1),
            builder.field(node, "table_id"),
            library.option_or(
                builder.field(node, "table_renamed_from"), "renamed_table", builder.field(node, "table_id")
            ),
        )

    # SqlName: Column(scope, id) "c", Constraint(scope, id) "k", Relation(id) "r", Table(id) "t"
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
                                    scope(builder.use("node")),
                                    SEPARATOR,
                                    library.accessor(builder.field(builder.use("node"), "def"), "id"),
                                ),
                            ),
                        ),
                        (
                            "constraint",
                            library.block_value(
                                builder.let(
                                    "constraint_id", library.accessor(builder.field(builder.use("node"), "def"), "id")
                                ),
                                builder.let(
                                    "names",
                                    library.new_list(
                                        "str",
                                        library.concatenate(
                                            "k",
                                            SEPARATOR,
                                            scope(builder.use("node")),
                                            SEPARATOR,
                                            builder.use("constraint_id"),
                                        ),
                                    ),
                                ),
                                library.if_(
                                    library.is_tag(
                                        library.accessor(builder.field(builder.use("node"), "def"), "type"),
                                        ["primary_key"],
                                    ),
                                    library.push(
                                        builder.use("names"),
                                        library.concatenate("r", SEPARATOR, builder.use("constraint_id")),
                                    ),
                                ),
                                builder.use("names"),
                            ),
                        ),
                        (
                            "index",
                            library.new_list(
                                "str",
                                library.concatenate(
                                    "r", SEPARATOR, library.accessor(builder.field(builder.use("node"), "def"), "id")
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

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
                                "old_table_id",
                                [
                                    (
                                        "some",
                                        library.some(
                                            "str", graph_id(library, GRAPH_ID_TABLE, builder.use("old_table_id"))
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
            ("lock", "str"),
            ("unlock", "str"),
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
                "provided_version",
                library.each(
                    builder.use("seen"),
                    "seen_version",
                    library.if_(
                        library.equal(
                            builder.use("seen_version"), library.tuple_element(builder.use("provided_version"), 0)
                        ),
                        library.return_value(
                            error_one(
                                library.concatenate(
                                    "Version ",
                                    library.to_string(library.tuple_element(builder.use("provided_version"), 0)),
                                    " was provided multiple times",
                                )
                            )
                        ),
                    ),
                ),
                library.push(builder.use("seen"), library.tuple_element(builder.use("provided_version"), 0)),
                library.if_(
                    library.not_(library.accessor(library.tuple_element(builder.use("provided_version"), 1), "built")),
                    library.panic(
                        "Version ",
                        library.to_string(library.tuple_element(builder.use("provided_version"), 0)),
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
                "provided_version",
                builder.let("version_number", library.tuple_element(builder.use("provided_version"), 0)),
                builder.let("version", library.tuple_element(builder.use("provided_version"), 1)),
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
                        entry("set_version", library.string("update __good_version set version = $1")),
                        entry(
                            "lock",
                            library.string(
                                "update __good_version set lock = 1 where rid = 0 and lock = 0 returning version"
                            ),
                        ),
                        entry("unlock", library.string("update __good_version set lock = 0")),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
