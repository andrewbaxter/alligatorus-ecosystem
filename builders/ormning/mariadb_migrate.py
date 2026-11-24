"""good-ormning-mariadb.atz, migration part: the node operations of `mariadb/graph/*.rs` and `migrate`, the migration
half of the crate's `generate` (good-ormning's `mariadb/mod.rs`: the per-version field/key checks, the graph
migration, the statement hash that lets an interrupted migration resume, the version table SQL)."""

from ..source_builder import entry
from . import migrate_common
from .common import contains, find, sorted_put
from .mariadb_schema import TEMPORAL
from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_FIELD, GRAPH_ID_INDEX, GRAPH_ID_TABLE, SEPARATOR, graph_id

CLAUSES = ("list", ("list", "str"))


def declare(library):
    builder, module_builder = library.builder, library.module_builder

    def new_tokens():
        return library.call("tokens_new")

    def tokens_push(tokens, text):
        return library.call_method(tokens, "s", library.string(text) if isinstance(text, str) else text)

    def tokens_push_identifier(tokens, identifier):
        return library.call_method(tokens, "id", identifier)

    def context_field(field):
        return library.accessor(library.argument_element(0), field)

    def one(text):
        """A clause list holding the single clause `text`."""
        return library.new_list(("list", "str"), library.new_list("str", text))

    def foreign_key_actions(tokens, foreign_key):
        out = []
        for which, clause in [("on_delete", "on delete"), ("on_update", "on update")]:
            out.append(
                builder.match_of(
                    builder.field(foreign_key, which),
                    "action_" + which,
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(tokens, clause),
                            tokens_push(tokens, library.call("foreign_key_action_sql", builder.use("action_" + which))),
                        ),
                    ),
                )
            )
        return builder.sequence(*out)

    def foreign_key_references(tokens, foreign_key):
        """`( locals ) references `remote` ( remotes )` and the actions."""
        return builder.sequence(
            tokens_push(tokens, "("),
            migrate_common.comma_identifiers(
                library,
                tokens,
                builder.field(foreign_key, "fields"),
                "local_field",
                lambda pair: library.tuple_element(pair, 0),
            ),
            tokens_push(tokens, ") references"),
            tokens_push_identifier(
                tokens,
                builder.call_method(
                    context_field("table_sql_names"), "get", builder.field(foreign_key, "remote_table")
                ),
            ),
            tokens_push(tokens, "("),
            migrate_common.comma_identifiers(
                library,
                tokens,
                builder.field(foreign_key, "fields"),
                "remote_field",
                lambda pair: library.tuple_element(pair, 1),
            ),
            tokens_push(tokens, ")"),
            foreign_key_actions(tokens, foreign_key),
        )

    # ---- field

    library.function(
        "column_definition",
        ("tup", "migrate_context", "str", "field"),
        "str",
        lambda: [
            builder.let(
                "path",
                library.new_list(
                    "str",
                    library.concatenate(
                        library.argument_element(1), ".", library.accessor(library.argument_element(2), "id")
                    ),
                ),
            ),
            builder.let("field_type", library.accessor(library.argument_element(2), "type")),
            builder.let("out", new_tokens()),
            tokens_push(builder.use("out"), library.call("to_sql_type", builder.use("field_type"))),
            library.if_else(
                builder.field(builder.use("field_type"), "type", "opt"),
                [tokens_push(builder.use("out"), "null")],
                [tokens_push(builder.use("out"), "not null")],
            ),
            builder.match_of(
                builder.field(builder.use("field_type"), "default"),
                "default",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let(
                            "default_sql",
                            library.call(
                                "migration_default_sql",
                                builder.tuple(
                                    library.argument_element(0),
                                    builder.use("path"),
                                    library.argument_element(1),
                                    library.argument_element(2),
                                    builder.use("default"),
                                ),
                            ),
                        ),
                        tokens_push(builder.use("out"), "default ("),
                        tokens_push(builder.use("out"), builder.use("default_sql")),
                        tokens_push(builder.use("out"), ")"),
                    ),
                ),
            ),
            library.return_value(library.call_method(builder.use("out"), "text")),
        ],
    )

    def option_equal(left, right, name, equal):
        return library.match(
            left,
            name + "_left",
            [
                (
                    "some",
                    library.match(
                        right,
                        name + "_right",
                        [
                            ("some", equal(builder.use(name + "_left"), builder.use(name + "_right"))),
                            ("none", library.false()),
                        ],
                    ),
                ),
                ("none", library.is_tag(right, ["none"])),
            ],
        )

    def variant_equal(left, right):
        from .mariadb_schema import VARIANTS

        return library.match(left, "_", [(variant, library.is_tag(right, [variant])) for variant in VARIANTS])

    library.function(
        "column_changed",
        ("tup", "node_field", "node_field"),
        "bool",
        lambda: [
            builder.let("new_type", library.accessor(builder.field(library.argument_element(0), "def"), "type")),
            builder.let("old_type", library.accessor(builder.field(library.argument_element(1), "def"), "type")),
            library.return_value(
                library.or_(
                    library.not_(
                        library.equal(
                            builder.field(builder.use("new_type"), "type", "opt"),
                            builder.field(builder.use("old_type"), "type", "opt"),
                        )
                    ),
                    library.not_(
                        library.call(
                            "primitive_equal",
                            builder.tuple(
                                builder.field(builder.use("new_type"), "type", "type", "type"),
                                builder.field(builder.use("old_type"), "type", "type", "type"),
                            ),
                        )
                    ),
                    library.not_(
                        library.equal(
                            builder.field(builder.use("new_type"), "auto_increment"),
                            builder.field(builder.use("old_type"), "auto_increment"),
                        )
                    ),
                    library.not_(
                        library.call(
                            "option_expr_equal",
                            builder.tuple(
                                builder.field(builder.use("new_type"), "default"),
                                builder.field(builder.use("old_type"), "default"),
                            ),
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("new_type"), "max_len"),
                            builder.field(builder.use("old_type"), "max_len"),
                            "max_length",
                            library.equal,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("new_type"), "precision"),
                            builder.field(builder.use("old_type"), "precision"),
                            "precision",
                            library.equal,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("new_type"), "scale"),
                            builder.field(builder.use("old_type"), "scale"),
                            "scale",
                            library.equal,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("new_type"), "variant"),
                            builder.field(builder.use("old_type"), "variant"),
                            "variant",
                            variant_equal,
                        )
                    ),
                )
            ),
        ],
    )

    def def_id(node):
        return library.accessor(builder.field(node, "def"), "id")

    library.function(
        "field_create_clauses",
        ("tup", "migrate_context", "node_field"),
        CLAUSES,
        lambda: [
            builder.let(
                "definition",
                library.call(
                    "column_definition",
                    builder.tuple(
                        library.argument_element(0),
                        builder.field(library.argument_element(1), "table_id"),
                        builder.field(library.argument_element(1), "def"),
                    ),
                ),
            ),
            builder.let("clause", new_tokens()),
            tokens_push(builder.use("clause"), "add column if not exists"),
            tokens_push_identifier(builder.use("clause"), def_id(library.argument_element(1))),
            tokens_push(builder.use("clause"), builder.use("definition")),
            library.return_value(one(library.call_method(builder.use("clause"), "text"))),
        ],
    )
    library.function(
        "field_delete_clauses",
        "node_field",
        CLAUSES,
        lambda: [
            builder.let("clause", new_tokens()),
            tokens_push(builder.use("clause"), "drop column if exists"),
            tokens_push_identifier(builder.use("clause"), def_id(builder.use("arg"))),
            library.return_value(one(library.call_method(builder.use("clause"), "text"))),
        ],
    )
    library.function(
        "field_update_clauses",
        ("tup", "migrate_context", "node_field", "node_field", "bool"),
        CLAUSES,
        lambda: [
            builder.let("new", library.argument_element(1)),
            builder.let("old", library.argument_element(2)),
            builder.let("renamed", library.not_(library.equal(def_id(builder.use("new")), def_id(builder.use("old"))))),
            builder.let(
                "changed", library.call("column_changed", builder.tuple(builder.use("new"), builder.use("old")))
            ),
            builder.let("out", library.new_list(("list", "str"))),
            library.if_(
                library.and_(library.argument_element(3), builder.use("renamed"), builder.use("changed")),
                builder.let(
                    "definition",
                    library.call(
                        "column_definition",
                        builder.tuple(
                            library.argument_element(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("clause", new_tokens()),
                tokens_push(builder.use("clause"), "change column if exists"),
                tokens_push_identifier(builder.use("clause"), def_id(builder.use("old"))),
                tokens_push_identifier(builder.use("clause"), def_id(builder.use("new"))),
                tokens_push(builder.use("clause"), builder.use("definition")),
                library.push(
                    builder.use("out"), library.new_list("str", library.call_method(builder.use("clause"), "text"))
                ),
                library.return_value(builder.use("out")),
            ),
            library.if_(
                builder.use("renamed"),
                builder.let("clause", new_tokens()),
                tokens_push(builder.use("clause"), "rename column if exists"),
                tokens_push_identifier(builder.use("clause"), def_id(builder.use("old"))),
                tokens_push(builder.use("clause"), "to"),
                tokens_push_identifier(builder.use("clause"), def_id(builder.use("new"))),
                library.push(
                    builder.use("out"), library.new_list("str", library.call_method(builder.use("clause"), "text"))
                ),
            ),
            library.if_(
                builder.use("changed"),
                builder.let(
                    "definition",
                    library.call(
                        "column_definition",
                        builder.tuple(
                            library.argument_element(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("clause", new_tokens()),
                tokens_push(builder.use("clause"), "modify column if exists"),
                tokens_push_identifier(builder.use("clause"), def_id(builder.use("new"))),
                tokens_push(builder.use("clause"), builder.use("definition")),
                library.push(
                    builder.use("out"), library.new_list("str", library.call_method(builder.use("clause"), "text"))
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    # ---- index

    library.function(
        "index_create_clauses",
        ("tup", "migrate_context", "node_index", "bool"),
        CLAUSES,
        lambda: [
            builder.let("index", builder.field(library.argument_element(1), "def")),
            builder.let("out", library.new_list("str")),
            library.if_(
                library.argument_element(2),
                builder.let("drop", new_tokens()),
                tokens_push(builder.use("drop"), "drop index if exists"),
                tokens_push_identifier(builder.use("drop"), library.accessor(builder.use("index"), "id")),
                library.push(builder.use("out"), library.call_method(builder.use("drop"), "text")),
            ),
            builder.let("clause", new_tokens()),
            tokens_push(builder.use("clause"), "add"),
            library.if_(library.accessor(builder.use("index"), "unique"), tokens_push(builder.use("clause"), "unique")),
            tokens_push(builder.use("clause"), "index"),
            library.if_(library.not_(library.argument_element(2)), tokens_push(builder.use("clause"), "if not exists")),
            tokens_push_identifier(builder.use("clause"), library.accessor(builder.use("index"), "id")),
            tokens_push(builder.use("clause"), "("),
            migrate_common.comma_identifiers(
                library,
                builder.use("clause"),
                library.accessor(builder.use("index"), "fields"),
                "index_field",
                lambda field_id: field_id,
            ),
            tokens_push(builder.use("clause"), ")"),
            library.push(builder.use("out"), library.call_method(builder.use("clause"), "text")),
            library.return_value(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.function(
        "index_delete_clauses",
        "node_index",
        CLAUSES,
        lambda: [
            builder.let("clause", new_tokens()),
            tokens_push(builder.use("clause"), "drop index if exists"),
            tokens_push_identifier(builder.use("clause"), def_id(builder.use("arg"))),
            library.return_value(one(library.call_method(builder.use("clause"), "text"))),
        ],
    )
    library.function(
        "index_update_clauses",
        ("tup", "node_index", "node_index"),
        CLAUSES,
        lambda: [
            library.if_(
                library.equal(def_id(library.argument_element(0)), def_id(library.argument_element(1))),
                library.return_value(library.new_list(("list", "str"))),
            ),
            builder.let("clause", new_tokens()),
            tokens_push(builder.use("clause"), "rename index if exists"),
            tokens_push_identifier(builder.use("clause"), def_id(library.argument_element(1))),
            tokens_push(builder.use("clause"), "to"),
            tokens_push_identifier(builder.use("clause"), def_id(library.argument_element(0))),
            library.return_value(one(library.call_method(builder.use("clause"), "text"))),
        ],
    )

    # ---- constraint

    library.function(
        "constraint_create_clauses",
        ("tup", "migrate_context", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            builder.let("constraint", builder.field(library.argument_element(1), "def")),
            builder.let("out", library.new_list("str")),
            builder.let("clause", new_tokens()),
            builder.match_of(
                library.accessor(builder.use("constraint"), "type"),
                "constraint_type",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("drop", new_tokens()),
                        tokens_push(builder.use("drop"), "drop index if exists"),
                        tokens_push_identifier(builder.use("drop"), library.string("PRIMARY")),
                        library.push(builder.use("out"), library.call_method(builder.use("drop"), "text")),
                        tokens_push(builder.use("clause"), "add primary key ("),
                        migrate_common.comma_identifiers(
                            library,
                            builder.use("clause"),
                            builder.field(builder.use("constraint_type"), "fields"),
                            "primary_field",
                            lambda field_id: field_id,
                        ),
                        tokens_push(builder.use("clause"), ")"),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        library.if_(
                            library.argument_element(2),
                            builder.let("drop", new_tokens()),
                            tokens_push(builder.use("drop"), "drop foreign key if exists"),
                            tokens_push_identifier(
                                builder.use("drop"), library.accessor(builder.use("constraint"), "id")
                            ),
                            library.push(builder.use("out"), library.call_method(builder.use("drop"), "text")),
                        ),
                        tokens_push(builder.use("clause"), "add constraint"),
                        tokens_push_identifier(
                            builder.use("clause"), library.accessor(builder.use("constraint"), "id")
                        ),
                        tokens_push(builder.use("clause"), "foreign key"),
                        library.if_(
                            library.not_(library.argument_element(2)),
                            tokens_push(builder.use("clause"), "if not exists"),
                        ),
                        foreign_key_references(builder.use("clause"), builder.use("constraint_type")),
                    ),
                ),
            ),
            library.push(builder.use("out"), library.call_method(builder.use("clause"), "text")),
            library.return_value(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.function(
        "constraint_delete_clauses",
        "node_constraint",
        CLAUSES,
        lambda: [
            builder.let("out", library.new_list("str")),
            builder.match_of(
                library.accessor(builder.field(builder.use("arg"), "def"), "type"),
                "_",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("clause", new_tokens()),
                        tokens_push(builder.use("clause"), "drop index if exists"),
                        tokens_push_identifier(builder.use("clause"), library.string("PRIMARY")),
                        library.push(builder.use("out"), library.call_method(builder.use("clause"), "text")),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        builder.let("clause", new_tokens()),
                        tokens_push(builder.use("clause"), "drop foreign key if exists"),
                        tokens_push_identifier(builder.use("clause"), def_id(builder.use("arg"))),
                        library.push(builder.use("out"), library.call_method(builder.use("clause"), "text")),
                        builder.let("index_clause", new_tokens()),
                        tokens_push(builder.use("index_clause"), "drop index if exists"),
                        tokens_push_identifier(builder.use("index_clause"), def_id(builder.use("arg"))),
                        library.push(builder.use("out"), library.call_method(builder.use("index_clause"), "text")),
                    ),
                ),
            ),
            library.return_value(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.function(
        "constraint_update_clauses",
        ("tup", "migrate_context", "node_constraint", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            library.if_(
                library.equal(def_id(library.argument_element(1)), def_id(library.argument_element(2))),
                library.return_value(library.new_list(("list", "str"))),
            ),
            library.return_value(
                library.match(
                    library.accessor(builder.field(library.argument_element(1), "def"), "type"),
                    "_",
                    [
                        ("primary_key", library.new_list(("list", "str"))),
                        (
                            "foreign_key",
                            library.block_value(
                                builder.let("out", library.new_list(("list", "str"))),
                                library.each(
                                    library.call("constraint_delete_clauses", library.argument_element(2)),
                                    "clause",
                                    library.push(builder.use("out"), builder.use("clause")),
                                ),
                                library.each(
                                    library.call(
                                        "constraint_create_clauses",
                                        builder.tuple(
                                            library.argument_element(0),
                                            library.argument_element(1),
                                            library.argument_element(3),
                                        ),
                                    ),
                                    "clause",
                                    library.push(builder.use("out"), builder.use("clause")),
                                ),
                                builder.use("out"),
                            ),
                        ),
                    ],
                )
            ),
        ],
    )

    # ---- table

    def table_create():
        node = library.argument_element(1)
        definition = library.accessor(node, "def")
        tokens = builder.use("tokens")
        return [
            builder.let("tokens", new_tokens()),
            tokens_push(tokens, "create table if not exists"),
            tokens_push_identifier(tokens, library.accessor(definition, "id")),
            tokens_push(tokens, "("),
            library.cell("first", library.true()),
            library.each(
                library.accessor(definition, "fields"),
                "field",
                library.if_(library.not_(library.cell_value("first")), tokens_push(tokens, ",")),
                library.cell_set("first", library.false()),
                tokens_push_identifier(tokens, library.accessor(builder.use("field"), "id")),
                tokens_push(
                    tokens,
                    library.call(
                        "column_definition",
                        builder.tuple(
                            library.argument_element(0), library.accessor(node, "table_id"), builder.use("field")
                        ),
                    ),
                ),
            ),
            library.each(
                library.accessor(node, "constraints"),
                "constraint",
                builder.module_builder.labeled(
                    "constraint_clause",
                    builder.sequence(
                        builder.match_of(
                            library.accessor(builder.use("constraint"), "type"),
                            "foreign_key",
                            builder.sequence(),
                            (
                                "foreign_key",
                                library.if_(
                                    library.not_(
                                        library.equal(
                                            builder.field(builder.use("foreign_key"), "remote_table"),
                                            library.accessor(node, "table_id"),
                                        )
                                    ),
                                    builder.module_builder.return_label("constraint_clause"),
                                ),
                            ),
                        ),
                        library.if_(library.not_(library.cell_value("first")), tokens_push(tokens, ",")),
                        library.cell_set("first", library.false()),
                        builder.match_of(
                            library.accessor(builder.use("constraint"), "type"),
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
                                        "primary_field",
                                        lambda field_id: field_id,
                                    ),
                                    tokens_push(tokens, ")"),
                                ),
                            ),
                            (
                                "foreign_key",
                                builder.sequence(
                                    tokens_push(tokens, "constraint"),
                                    tokens_push_identifier(tokens, library.accessor(builder.use("constraint"), "id")),
                                    tokens_push(tokens, "foreign key"),
                                    foreign_key_references(tokens, builder.use("constraint_type")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.each(
                library.accessor(node, "indices"),
                "index",
                library.if_(library.not_(library.cell_value("first")), tokens_push(tokens, ",")),
                library.cell_set("first", library.false()),
                library.if_(library.accessor(builder.use("index"), "unique"), tokens_push(tokens, "unique")),
                tokens_push(tokens, "index"),
                tokens_push_identifier(tokens, library.accessor(builder.use("index"), "id")),
                tokens_push(tokens, "("),
                migrate_common.comma_identifiers(
                    library,
                    tokens,
                    library.accessor(builder.use("index"), "fields"),
                    "index_field",
                    lambda field_id: field_id,
                ),
                tokens_push(tokens, ")"),
            ),
            tokens_push(tokens, ")"),
            library.push(context_field("statements"), library.call_method(tokens, "text")),
        ]

    library.function("table_create", ("tup", "migrate_context", "node_table"), None, table_create)
    library.function(
        "table_delete",
        ("tup", "migrate_context", "node_table"),
        None,
        lambda: [
            builder.let("tokens", new_tokens()),
            tokens_push(builder.use("tokens"), "drop table if exists"),
            tokens_push_identifier(
                builder.use("tokens"), library.accessor(library.accessor(library.argument_element(1), "def"), "id")
            ),
            library.push(context_field("statements"), library.call_method(builder.use("tokens"), "text")),
        ],
    )
    library.function(
        "table_update",
        ("tup", "migrate_context", "node_table", "node_table"),
        None,
        lambda: [
            library.if_(
                library.not_(
                    library.equal(
                        library.accessor(library.accessor(library.argument_element(2), "def"), "id"),
                        library.accessor(library.accessor(library.argument_element(1), "def"), "id"),
                    )
                ),
                builder.let("tokens", new_tokens()),
                tokens_push(builder.use("tokens"), "rename table if exists"),
                tokens_push_identifier(
                    builder.use("tokens"), library.accessor(library.accessor(library.argument_element(2), "def"), "id")
                ),
                tokens_push(builder.use("tokens"), "to"),
                tokens_push_identifier(
                    builder.use("tokens"), library.accessor(library.accessor(library.argument_element(1), "def"), "id")
                ),
                library.push(context_field("statements"), library.call_method(builder.use("tokens"), "text")),
            )
        ],
    )

    # ---- apply

    def child_description(kind, node):
        return library.concatenate(kind + " ", builder.field(node, "table_id"), ".", def_id(node))

    library.function(
        "rename_pair",
        ("tup", "node", "node"),
        ("opt", ("tup", "str", "str")),
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "new_node",
                    [
                        (
                            kind,
                            library.match(
                                library.argument_element(1),
                                "old_node",
                                [
                                    (
                                        kind,
                                        library.some(
                                            ("tup", "str", "str"),
                                            builder.tuple(
                                                (
                                                    library.concatenate(
                                                        "table ",
                                                        library.accessor(
                                                            library.accessor(builder.use("old_node"), "def"), "id"
                                                        ),
                                                    )
                                                    if kind == "table"
                                                    else child_description(label, builder.use("old_node"))
                                                ),
                                                (
                                                    library.concatenate(
                                                        "table ",
                                                        library.accessor(
                                                            library.accessor(builder.use("new_node"), "def"), "id"
                                                        ),
                                                    )
                                                    if kind == "table"
                                                    else child_description(label, builder.use("new_node"))
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                                library.none(("tup", "str", "str")),
                            ),
                        )
                        for kind, label in [
                            ("table", "table"),
                            ("field", "column"),
                            ("index", "index"),
                            ("constraint", "constraint"),
                        ]
                    ],
                )
            )
        ],
    )

    def describe(node):
        return library.match(
            node,
            "node",
            [
                (
                    "table",
                    library.concatenate("table ", library.accessor(library.accessor(builder.use("node"), "def"), "id")),
                ),
                ("field", child_description("field", builder.use("node"))),
                ("constraint", child_description("constraint", builder.use("node"))),
                ("index", child_description("index", builder.use("node"))),
            ],
        )

    no_table = lambda: builder.tuple(library.string(""), library.new_list(("list", "str")))  # noqa: E731

    library.function(
        "op_clauses",
        ("tup", "migrate_context", "op", "bool"),
        ("tup", "str", CLAUSES),
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(1),
                    "payload",
                    [
                        (
                            "create",
                            library.match(
                                builder.use("payload"),
                                "node",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call(
                                                "field_create_clauses",
                                                builder.tuple(library.argument_element(0), builder.use("node")),
                                            ),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call(
                                                "index_create_clauses",
                                                builder.tuple(
                                                    library.argument_element(0),
                                                    builder.use("node"),
                                                    library.argument_element(2),
                                                ),
                                            ),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call(
                                                "constraint_create_clauses",
                                                builder.tuple(
                                                    library.argument_element(0),
                                                    builder.use("node"),
                                                    library.argument_element(2),
                                                ),
                                            ),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "delete",
                            library.match(
                                builder.use("payload"),
                                "node",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call("field_delete_clauses", builder.use("node")),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call("index_delete_clauses", builder.use("node")),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("node"), "table_id"),
                                            library.call("constraint_delete_clauses", builder.use("node")),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "update",
                            library.match(
                                builder.field(builder.use("payload"), "new"),
                                "new_node",
                                [
                                    (
                                        "field",
                                        library.match(
                                            builder.field(builder.use("payload"), "old"),
                                            "old_node",
                                            [
                                                (
                                                    "field",
                                                    builder.tuple(
                                                        builder.field(builder.use("new_node"), "table_id"),
                                                        library.call(
                                                            "field_update_clauses",
                                                            builder.tuple(
                                                                library.argument_element(0),
                                                                builder.use("new_node"),
                                                                builder.use("old_node"),
                                                                library.argument_element(2),
                                                            ),
                                                        ),
                                                    ),
                                                )
                                            ],
                                            no_table(),
                                        ),
                                    ),
                                    (
                                        "index",
                                        library.match(
                                            builder.field(builder.use("payload"), "old"),
                                            "old_node",
                                            [
                                                (
                                                    "index",
                                                    builder.tuple(
                                                        builder.field(builder.use("new_node"), "table_id"),
                                                        library.call(
                                                            "index_update_clauses",
                                                            builder.tuple(
                                                                builder.use("new_node"), builder.use("old_node")
                                                            ),
                                                        ),
                                                    ),
                                                )
                                            ],
                                            no_table(),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        library.match(
                                            builder.field(builder.use("payload"), "old"),
                                            "old_node",
                                            [
                                                (
                                                    "constraint",
                                                    builder.tuple(
                                                        builder.field(builder.use("new_node"), "table_id"),
                                                        library.call(
                                                            "constraint_update_clauses",
                                                            builder.tuple(
                                                                library.argument_element(0),
                                                                builder.use("new_node"),
                                                                builder.use("old_node"),
                                                                library.argument_element(2),
                                                            ),
                                                        ),
                                                    ),
                                                )
                                            ],
                                            no_table(),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def error(message):
        return library.call_method(context_field("errs"), "err", builder.tuple(library.new_list("str"), message))

    library.function(
        "node_apply",
        ("tup", "migrate_context", ("list", "op")),
        None,
        lambda: [
            library.if_(
                library.equal(library.length(library.argument_element(1)), library.int_(1)),
                builder.match_of(
                    library.get(library.argument_element(1), library.int_(0)),
                    "single_operation",
                    None,
                    (
                        "create",
                        builder.match_of(
                            builder.use("single_operation"),
                            "node",
                            builder.sequence(),
                            (
                                "table",
                                builder.sequence(
                                    library.call(
                                        "table_create", builder.tuple(library.argument_element(0), builder.use("node"))
                                    ),
                                    library.return_nothing(),
                                ),
                            ),
                        ),
                    ),
                    (
                        "delete",
                        builder.match_of(
                            builder.use("single_operation"),
                            "node",
                            builder.sequence(),
                            (
                                "table",
                                builder.sequence(
                                    library.call(
                                        "table_delete", builder.tuple(library.argument_element(0), builder.use("node"))
                                    ),
                                    library.return_nothing(),
                                ),
                            ),
                        ),
                    ),
                    (
                        "update",
                        builder.match_of(
                            builder.field(builder.use("single_operation"), "new"),
                            "new_node",
                            builder.sequence(),
                            (
                                "table",
                                builder.match_of(
                                    builder.field(builder.use("single_operation"), "old"),
                                    "old_node",
                                    builder.sequence(),
                                    (
                                        "table",
                                        builder.sequence(
                                            library.call(
                                                "table_update",
                                                builder.tuple(
                                                    library.argument_element(0),
                                                    builder.use("new_node"),
                                                    builder.use("old_node"),
                                                ),
                                            ),
                                            library.return_nothing(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("merged", library.less(library.int_(1), library.length(library.argument_element(1)))),
            builder.let("renamed_from", library.new_list("str")),
            builder.let("renames", library.new_list(("tup", "str", "str"))),
            library.each(
                library.argument_element(1),
                "operation",
                builder.match_of(
                    builder.use("operation"),
                    "update",
                    builder.sequence(),
                    (
                        "update",
                        builder.match_of(
                            library.call(
                                "rename_pair",
                                builder.tuple(
                                    builder.field(builder.use("update"), "new"),
                                    builder.field(builder.use("update"), "old"),
                                ),
                            ),
                            "rename_pair",
                            builder.sequence(),
                            (
                                "some",
                                library.if_(
                                    library.not_(
                                        library.equal(
                                            library.tuple_element(builder.use("rename_pair"), 0),
                                            library.tuple_element(builder.use("rename_pair"), 1),
                                        )
                                    ),
                                    library.push(
                                        builder.use("renamed_from"),
                                        library.tuple_element(builder.use("rename_pair"), 0),
                                    ),
                                    library.push(builder.use("renames"), builder.use("rename_pair")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.cell("swap", library.false()),
            library.each(
                builder.use("renames"),
                "rename",
                library.if_(
                    contains(
                        library,
                        builder.use("renamed_from"),
                        lambda element: element,
                        library.tuple_element(builder.use("rename"), 1),
                    ),
                    library.cell_set("swap", library.true()),
                ),
            ),
            library.if_(
                library.and_(builder.use("merged"), library.cell_value("swap")),
                builder.let("parts", library.new_list("str")),
                library.each(
                    builder.use("renames"),
                    "rename",
                    library.push(
                        builder.use("parts"),
                        library.concatenate(
                            library.tuple_element(builder.use("rename"), 0),
                            " to ",
                            library.tuple_element(builder.use("rename"), 1),
                        ),
                    ),
                ),
                error(
                    library.concatenate(
                        "These renames swap names, which can't be done safely in one migration step; rename through a"
                        " temporary name in an intermediate version instead: ",
                        library.join(builder.use("parts"), ", "),
                    )
                ),
                library.return_nothing(),
            ),
            library.cell("table_id", library.none("str")),
            builder.let("statements", library.new_list(("list", "str"))),
            library.each(
                library.argument_element(1),
                "operation",
                builder.let(
                    "operation_clauses",
                    library.call(
                        "op_clauses",
                        builder.tuple(library.argument_element(0), builder.use("operation"), builder.use("merged")),
                    ),
                ),
                builder.let("operation_table_id", library.tuple_element(builder.use("operation_clauses"), 0)),
                library.if_(
                    library.or_(
                        library.equal(builder.use("operation_table_id"), library.string("")),
                        library.match(
                            library.cell_value("table_id"),
                            "current_table_id",
                            [
                                (
                                    "some",
                                    library.not_(
                                        library.equal(
                                            builder.use("current_table_id"), builder.use("operation_table_id")
                                        )
                                    ),
                                ),
                                ("none", library.false()),
                            ],
                        ),
                    ),
                    builder.let("parts", library.new_list("str")),
                    library.each(
                        library.argument_element(1),
                        "listed_operation",
                        library.push(
                            builder.use("parts"),
                            library.match(
                                builder.use("listed_operation"),
                                "listed_payload",
                                [
                                    ("create", library.concatenate("create ", describe(builder.use("listed_payload")))),
                                    ("delete", library.concatenate("delete ", describe(builder.use("listed_payload")))),
                                    (
                                        "update",
                                        library.concatenate(
                                            "update ", describe(builder.field(builder.use("listed_payload"), "new"))
                                        ),
                                    ),
                                ],
                            ),
                        ),
                    ),
                    error(
                        library.concatenate(
                            "These schema changes depend on each other and MariaDB can only make them together within"
                            " one table, split them across versions: ",
                            library.join(builder.use("parts"), ", "),
                        )
                    ),
                    library.return_nothing(),
                ),
                library.if_(
                    library.is_tag(library.cell_value("table_id"), ["none"]),
                    library.cell_set("table_id", library.some("str", builder.use("operation_table_id"))),
                ),
                library.each(
                    library.tuple_element(builder.use("operation_clauses"), 1),
                    "clause_group",
                    library.push(builder.use("statements"), builder.use("clause_group")),
                ),
            ),
            library.if_(library.is_tag(library.cell_value("table_id"), ["none"]), library.return_nothing()),
            builder.let("altered_table_id", library.unwrap(library.cell_value("table_id"), "table id missing")),
            library.cell("groups", builder.use("statements")),
            library.if_(
                builder.use("merged"),
                builder.let("flat", library.new_list("str")),
                library.each(
                    builder.use("statements"),
                    "clause_group",
                    library.each(
                        builder.use("clause_group"),
                        "clause",
                        library.if_(
                            library.not_(
                                contains(library, builder.use("flat"), lambda element: element, builder.use("clause"))
                            ),
                            library.push(builder.use("flat"), builder.use("clause")),
                        ),
                    ),
                ),
                library.cell_set("groups", library.new_list(("list", "str"), builder.use("flat"))),
            ),
            library.each(
                library.cell_value("groups"),
                "clause_group",
                builder.let("tokens", new_tokens()),
                tokens_push(builder.use("tokens"), "alter table"),
                tokens_push_identifier(builder.use("tokens"), builder.use("altered_table_id")),
                library.cell("first", library.true()),
                library.each(
                    builder.use("clause_group"),
                    "clause",
                    library.if_(library.not_(library.cell_value("first")), tokens_push(builder.use("tokens"), ",")),
                    library.cell_set("first", library.false()),
                    tokens_push(builder.use("tokens"), builder.use("clause")),
                ),
                library.push(context_field("statements"), library.call_method(builder.use("tokens"), "text")),
            ),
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
                                            library.call(
                                                "pairs_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left_constraint"), "fields"),
                                                    builder.field(builder.use("right_constraint"), "fields"),
                                                ),
                                            ),
                                            library.call(
                                                "foreign_key_action_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left_constraint"), "on_delete"),
                                                    builder.field(builder.use("right_constraint"), "on_delete"),
                                                ),
                                            ),
                                            library.call(
                                                "foreign_key_action_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("left_constraint"), "on_update"),
                                                    builder.field(builder.use("right_constraint"), "on_update"),
                                                ),
                                            ),
                                            library.equal(
                                                builder.field(builder.use("left_constraint"), "remote_table"),
                                                builder.field(builder.use("right_constraint"), "remote_table"),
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

    def created(key):
        return builder.call_method(library.argument_element(2), "has", key)

    def compare(tag):
        return library.variant("comparison", tag)

    def same_kind(kind, body):
        return library.match(
            library.argument_element(1), "old_node", [(kind, body)], library.panic("compare across node kinds")
        )

    new_node, old_node = builder.use("node"), builder.use("old_node")
    library.function(
        "node_compare",
        ("tup", "node", "node", ("map", "str", "int_box")),
        "comparison",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "node",
                    [
                        (
                            "table",
                            same_kind(
                                "table",
                                library.if_value(
                                    library.not_(
                                        library.equal(
                                            library.accessor(library.accessor(old_node, "def"), "id"),
                                            library.accessor(library.accessor(new_node, "def"), "id"),
                                        )
                                    ),
                                    compare("update"),
                                    compare("do_nothing"),
                                ),
                            ),
                        ),
                        (
                            "field",
                            same_kind(
                                "field",
                                library.if_value(
                                    created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                    compare("recreate"),
                                    library.if_value(
                                        library.or_(
                                            library.not_(library.equal(def_id(new_node), def_id(old_node))),
                                            library.not_(
                                                library.equal(
                                                    builder.field(new_node, "table_id"),
                                                    builder.field(old_node, "table_id"),
                                                )
                                            ),
                                            library.call("column_changed", builder.tuple(new_node, old_node)),
                                        ),
                                        compare("update"),
                                        compare("do_nothing"),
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
                                        created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                        library.not_(
                                            library.equal(
                                                library.accessor(builder.field(new_node, "def"), "unique"),
                                                library.accessor(builder.field(old_node, "def"), "unique"),
                                            )
                                        ),
                                        library.not_(
                                            strings_equal(
                                                builder.field(new_node, "fields_old_ids"),
                                                library.accessor(builder.field(old_node, "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    compare("recreate"),
                                    library.if_value(
                                        library.not_(library.equal(def_id(new_node), def_id(old_node))),
                                        compare("update"),
                                        compare("do_nothing"),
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
                                        created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                        library.not_(
                                            library.call(
                                                "constraint_type_equal",
                                                builder.tuple(
                                                    builder.field(new_node, "type_old_ids"),
                                                    library.accessor(builder.field(old_node, "def"), "type"),
                                                ),
                                            )
                                        ),
                                        library.block_value(
                                            library.cell("any_created", library.false()),
                                            library.each(
                                                builder.field(new_node, "remote_keys"),
                                                "remote_key",
                                                library.if_(
                                                    created(builder.use("remote_key")),
                                                    library.cell_set("any_created", library.true()),
                                                ),
                                            ),
                                            library.cell_value("any_created"),
                                        ),
                                        library.and_(
                                            library.is_tag(
                                                library.accessor(builder.field(new_node, "def"), "type"),
                                                ["foreign_key"],
                                            ),
                                            library.not_(
                                                strings_equal(
                                                    builder.field(new_node, "column_types"),
                                                    builder.field(old_node, "column_types"),
                                                )
                                            ),
                                        ),
                                    ),
                                    compare("recreate"),
                                    library.if_value(
                                        library.not_(library.equal(def_id(new_node), def_id(old_node))),
                                        compare("update"),
                                        compare("do_nothing"),
                                    ),
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def same_table(node):
        return library.equal(builder.field(node, "table_id"), library.accessor(builder.use("root"), "table_id"))

    def coalesce(create):
        node = builder.use("node")
        absorbed_constraint = library.and_(
            same_table(node),
            library.match(
                library.accessor(builder.field(node, "def"), "type"),
                "constraint_type",
                [
                    ("primary_key", library.true()),
                    (
                        "foreign_key",
                        library.equal(
                            builder.field(builder.use("constraint_type"), "remote_table"),
                            library.accessor(builder.use("root"), "table_id"),
                        ),
                    ),
                ],
            ),
        )

        def absorb(condition, extra):
            return library.if_value(
                condition,
                library.block_value(*extra, library.none("node")),
                library.some("node", library.argument_element(1)),
            )

        cases = [
            ("field", absorb(same_table(node), [])),
            (
                "constraint",
                absorb(
                    absorbed_constraint,
                    (
                        [library.call_method(builder.use("root"), "put_constraint", builder.field(node, "def"))]
                        if create
                        else []
                    ),
                ),
            ),
            (
                "index",
                absorb(
                    same_table(node),
                    (
                        [library.call_method(builder.use("root"), "put_index", builder.field(node, "def"))]
                        if create
                        else []
                    ),
                ),
            ),
            ("table", library.some("node", library.argument_element(1))),
        ]
        return [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "root",
                    [("table", library.match(library.argument_element(1), "node", cases))],
                    library.some("node", library.argument_element(1)),
                )
            )
        ]

    library.function("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    library.function("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))

    def scope(node):
        # the crate's `names` scope: the current table id for the old names, the old one for the new names
        return library.if_value(
            library.argument_element(1),
            builder.field(node, "table_id"),
            library.option_or(
                builder.field(node, "table_renamed_from"), "table_renamed_from", builder.field(node, "table_id")
            ),
        )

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
                                    "t", SEPARATOR, library.accessor(library.accessor(new_node, "def"), "id")
                                ),
                            ),
                        ),
                        (
                            "field",
                            library.new_list(
                                "str", library.concatenate("c", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node))
                            ),
                        ),
                        (
                            "constraint",
                            library.match(
                                library.accessor(builder.field(new_node, "def"), "type"),
                                "_",
                                [
                                    (
                                        "primary_key",
                                        library.new_list(
                                            "str",
                                            library.concatenate("i", SEPARATOR, scope(new_node), SEPARATOR, "PRIMARY"),
                                        ),
                                    ),
                                    (
                                        "foreign_key",
                                        library.new_list(
                                            "str",
                                            library.concatenate("f", SEPARATOR, def_id(new_node)),
                                            library.concatenate(
                                                "i", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node)
                                            ),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        (
                            "index",
                            library.new_list(
                                "str", library.concatenate("i", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node))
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
                                library.accessor(library.accessor(new_node, "def"), "renamed_from"),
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
                        ("field", migrate_common.child_renamed(library, new_node, GRAPH_ID_FIELD)),
                        ("constraint", migrate_common.child_renamed(library, new_node, GRAPH_ID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(library, new_node, GRAPH_ID_INDEX)),
                    ],
                )
            )
        ],
    )

    # ---- ordering (auto increment columns must stay keyed while they're auto increment)

    PAIR = ("tup", "str", "str")

    def first_with(list_, table):
        return library.if_value(
            library.less(library.int_(0), library.length(list_)),
            library.some(PAIR, builder.tuple(table, library.get(list_, library.int_(0)))),
            library.none(PAIR),
        )

    def old_table(node):
        return library.option_or(
            builder.field(node, "table_renamed_from"), "table_renamed_from", builder.field(node, "table_id")
        )

    library.function(
        "leading_column_new",
        "node",
        ("opt", PAIR),
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"),
                    "node",
                    [
                        (
                            "index",
                            first_with(
                                builder.field(builder.use("node"), "fields_old_ids"), old_table(builder.use("node"))
                            ),
                        ),
                        (
                            "constraint",
                            library.match(
                                builder.field(builder.use("node"), "type_old_ids"),
                                "primary_key",
                                [
                                    (
                                        "primary_key",
                                        first_with(
                                            builder.field(builder.use("primary_key"), "fields"),
                                            old_table(builder.use("node")),
                                        ),
                                    )
                                ],
                                library.none(PAIR),
                            ),
                        ),
                    ],
                    library.none(PAIR),
                )
            )
        ],
    )
    library.object(
        "ordered_column",
        [
            ("key", "str"),
            ("kept_key", "bool"),
            ("needed_before", "bool"),
            ("add_keys", ("list", "int")),
            ("remove_keys", ("list", "int")),
            ("add_need", ("list", "int")),
            ("remove_need", ("list", "int")),
        ],
    )
    library.method(
        "ordered_column",
        "set_kept",
        "()",
        None,
        lambda: [builder.module_builder.set(library.inner("kept_key"), library.true())],
    )
    library.method(
        "ordered_column",
        "or_needed",
        "bool",
        None,
        lambda: [
            builder.module_builder.set(
                library.inner("needed_before"), library.or_(library.inner("needed_before"), builder.use("arg"))
            )
        ],
    )
    library.function(
        "column_entry",
        ("tup", ("list", "ordered_column"), "str", "str"),
        "ordered_column",
        lambda: [
            builder.let(
                "key", library.concatenate(library.argument_element(1), SEPARATOR, library.argument_element(2))
            ),
            builder.match_of(
                find(
                    library,
                    library.argument_element(0),
                    lambda column: library.accessor(column, "key"),
                    builder.use("key"),
                    "ordered_column",
                ),
                "column",
                builder.sequence(),
                ("some", library.return_value(builder.use("column"))),
            ),
            builder.let(
                "column",
                library.new(
                    "ordered_column",
                    entry("key", builder.use("key")),
                    entry("kept_key", library.false()),
                    entry("needed_before", library.false()),
                    entry("add_keys", library.new_list("int")),
                    entry("remove_keys", library.new_list("int")),
                    entry("add_need", library.new_list("int")),
                    entry("remove_need", library.new_list("int")),
                ),
            ),
            sorted_put(
                library,
                library.argument_element(0),
                builder.use("column"),
                lambda column: library.accessor(column, "key"),
            ),
            library.return_value(builder.use("column")),
        ],
    )

    def column_entry(table, column):
        return library.call("column_entry", builder.tuple(builder.use("columns"), table, column))

    def field_old_column(node):
        return old_table(node), library.option_or(
            library.accessor(builder.field(node, "def"), "renamed_from"), "renamed_from", def_id(node)
        )

    def auto(node):
        return builder.field(library.accessor(builder.field(node, "def"), "type"), "auto_increment")

    library.function(
        "node_ordering",
        ("tup", ("list", ("tup", "node", "int")), ("list", "op")),
        ("list", ("tup", "int", "int")),
        lambda: [
            builder.let("columns", library.new_list("ordered_column")),
            library.each(
                library.argument_element(0),
                "node_entry",
                builder.let("node", library.tuple_element(builder.use("node_entry"), 0)),
                builder.let("operation_index", library.tuple_element(builder.use("node_entry"), 1)),
                builder.match_of(
                    library.call("leading_column_new", builder.use("node")),
                    "leading_column",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.or_(
                                library.equal(builder.use("operation_index"), library.int_(-1)),
                                library.is_tag(
                                    library.get(library.argument_element(1), builder.use("operation_index")), ["update"]
                                ),
                            ),
                            library.call_method(
                                column_entry(
                                    library.tuple_element(builder.use("leading_column"), 0),
                                    library.tuple_element(builder.use("leading_column"), 1),
                                ),
                                "set_kept",
                            ),
                        ),
                    ),
                ),
                library.if_(
                    library.equal(builder.use("operation_index"), library.int_(-1)),
                    builder.match_of(
                        builder.use("node"),
                        "field",
                        builder.sequence(),
                        (
                            "field",
                            library.call_method(
                                column_entry(*field_old_column(builder.use("field"))),
                                "or_needed",
                                auto(builder.use("field")),
                            ),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.length(library.argument_element(1)),
                "i",
                builder.match_of(
                    library.get(library.argument_element(1), builder.use("i")),
                    "operation",
                    None,
                    (
                        "create",
                        builder.match_of(
                            builder.use("operation"),
                            "node",
                            builder.match_of(
                                library.call("leading_column_new", builder.use("operation")),
                                "leading_column",
                                builder.sequence(),
                                (
                                    "some",
                                    library.push(
                                        library.accessor(
                                            column_entry(
                                                library.tuple_element(builder.use("leading_column"), 0),
                                                library.tuple_element(builder.use("leading_column"), 1),
                                            ),
                                            "add_keys",
                                        ),
                                        builder.use("i"),
                                    ),
                                ),
                            ),
                            (
                                "field",
                                library.if_(
                                    auto(builder.use("node")),
                                    library.push(
                                        library.accessor(
                                            column_entry(*field_old_column(builder.use("node"))), "add_need"
                                        ),
                                        builder.use("i"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    (
                        "delete",
                        builder.match_of(
                            builder.use("operation"),
                            "node",
                            builder.sequence(),
                            (
                                "field",
                                library.if_(
                                    auto(builder.use("node")),
                                    builder.let(
                                        "deleted_column",
                                        column_entry(
                                            builder.field(builder.use("node"), "table_id"), def_id(builder.use("node"))
                                        ),
                                    ),
                                    library.call_method(builder.use("deleted_column"), "or_needed", library.true()),
                                    library.push(
                                        library.accessor(builder.use("deleted_column"), "remove_need"), builder.use("i")
                                    ),
                                ),
                            ),
                            (
                                "index",
                                library.if_(
                                    library.less(
                                        library.int_(0),
                                        library.length(
                                            library.accessor(builder.field(builder.use("node"), "def"), "fields")
                                        ),
                                    ),
                                    library.push(
                                        library.accessor(
                                            column_entry(
                                                builder.field(builder.use("node"), "table_id"),
                                                library.get(
                                                    library.accessor(
                                                        builder.field(builder.use("node"), "def"), "fields"
                                                    ),
                                                    library.int_(0),
                                                ),
                                            ),
                                            "remove_keys",
                                        ),
                                        builder.use("i"),
                                    ),
                                ),
                            ),
                            (
                                "constraint",
                                builder.match_of(
                                    library.accessor(builder.field(builder.use("node"), "def"), "type"),
                                    "primary_key",
                                    builder.sequence(),
                                    (
                                        "primary_key",
                                        library.if_(
                                            library.less(
                                                library.int_(0),
                                                library.length(builder.field(builder.use("primary_key"), "fields")),
                                            ),
                                            library.push(
                                                library.accessor(
                                                    column_entry(
                                                        builder.field(builder.use("node"), "table_id"),
                                                        library.get(
                                                            builder.field(builder.use("primary_key"), "fields"),
                                                            library.int_(0),
                                                        ),
                                                    ),
                                                    "remove_keys",
                                                ),
                                                builder.use("i"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    (
                        "update",
                        builder.match_of(
                            builder.field(builder.use("operation"), "new"),
                            "new_field",
                            builder.sequence(),
                            (
                                "field",
                                builder.match_of(
                                    builder.field(builder.use("operation"), "old"),
                                    "old_field",
                                    builder.sequence(),
                                    (
                                        "field",
                                        builder.sequence(
                                            builder.let(
                                                "updated_column",
                                                column_entry(
                                                    builder.field(builder.use("old_field"), "table_id"),
                                                    def_id(builder.use("old_field")),
                                                ),
                                            ),
                                            library.call_method(
                                                builder.use("updated_column"),
                                                "or_needed",
                                                auto(builder.use("old_field")),
                                            ),
                                            library.if_(
                                                library.and_(
                                                    auto(builder.use("old_field")),
                                                    library.not_(auto(builder.use("new_field"))),
                                                ),
                                                library.push(
                                                    library.accessor(builder.use("updated_column"), "remove_need"),
                                                    builder.use("i"),
                                                ),
                                            ),
                                            library.if_(
                                                library.and_(
                                                    library.not_(auto(builder.use("old_field"))),
                                                    auto(builder.use("new_field")),
                                                ),
                                                library.push(
                                                    library.accessor(builder.use("updated_column"), "add_need"),
                                                    builder.use("i"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("out", library.new_list(("tup", "int", "int"))),
            library.each(
                builder.use("columns"),
                "column",
                builder.module_builder.labeled(
                    "column_order",
                    builder.sequence(
                        library.if_(
                            library.accessor(builder.use("column"), "kept_key"),
                            builder.module_builder.return_label("column_order"),
                        ),
                        library.if_(
                            library.accessor(builder.use("column"), "needed_before"),
                            library.each(
                                library.accessor(builder.use("column"), "remove_keys"),
                                "remove_key_operation",
                                library.each(
                                    library.accessor(builder.use("column"), "add_keys"),
                                    "add_key_operation",
                                    library.push(
                                        builder.use("out"),
                                        builder.tuple(
                                            builder.use("add_key_operation"), builder.use("remove_key_operation")
                                        ),
                                    ),
                                ),
                                library.each(
                                    library.accessor(builder.use("column"), "remove_need"),
                                    "remove_need_operation",
                                    library.push(
                                        builder.use("out"),
                                        builder.tuple(
                                            builder.use("remove_need_operation"), builder.use("remove_key_operation")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        library.each(
                            library.accessor(builder.use("column"), "add_need"),
                            "add_need_operation",
                            library.each(
                                library.accessor(builder.use("column"), "add_keys"),
                                "add_key_operation",
                                library.push(
                                    builder.use("out"),
                                    builder.tuple(builder.use("add_key_operation"), builder.use("add_need_operation")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )

    # ---- the per-version checks of `generate`

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    def unsigned_to_long(value):
        return module_builder.as_(value, module_builder.types_long())

    def version_error(*parts):
        return library.call_method(
            library.argument_element(0), "err", builder.tuple(builder.use("table_path"), library.concatenate(*parts))
        )

    def prim_of(field):
        return builder.field(library.accessor(field, "type"), "type", "type", "type")

    library.function(
        "field_unbounded",
        "field",
        "bool",
        lambda: [
            builder.let("field_type", library.accessor(builder.use("arg"), "type")),
            library.return_value(
                library.match(
                    builder.field(builder.use("field_type"), "variant"),
                    "variant",
                    [
                        (
                            "some",
                            library.is_tag(
                                builder.use("variant"),
                                ["tiny_text", "text", "medium_text", "tiny_blob", "blob", "medium_blob"],
                            ),
                        ),
                        (
                            "none",
                            library.and_(
                                library.is_tag(
                                    builder.field(builder.use("field_type"), "type", "type", "type"),
                                    ["string", "bytes"],
                                ),
                                library.is_tag(builder.field(builder.use("field_type"), "max_len"), ["none"]),
                            ),
                        ),
                    ],
                )
            ),
        ],
    )
    KEY_MESSAGE = (
        " but has no maximum length; MariaDB needs string and bytes fields to have a maximum length (`max_len`) to be"
        " used in keys"
    )
    library.function(
        "key_fields",
        ("tup", "errs", ("list", "str"), "table", ("list", "str"), "str"),
        None,
        lambda: [
            library.each(
                library.argument_element(3),
                "field_id",
                builder.match_of(
                    find(
                        library,
                        library.accessor(library.argument_element(2), "fields"),
                        lambda element: library.accessor(element, "id"),
                        builder.use("field_id"),
                        "field",
                    ),
                    "field",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.call("field_unbounded", builder.use("field")),
                            library.call_method(
                                library.argument_element(0),
                                "err",
                                builder.tuple(
                                    library.argument_element(1),
                                    library.concatenate(
                                        "Field ",
                                        builder.use("field_id"),
                                        " is used in ",
                                        library.argument_element(4),
                                        KEY_MESSAGE,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )

    def field_checks():
        field = builder.use("field")
        field_type = library.accessor(field, "type")
        field_id = library.accessor(field, "id")
        base = prim_of(field)
        return [
            builder.let(
                "is_time", library.is_tag(base, [tag for tag, kind in TEMPORAL.items() if kind in ("datetime", "time")])
            ),
            builder.let("is_decimal", library.is_tag(base, ["decimal"])),
            builder.match_of(
                builder.field(field_type, "precision"),
                "precision_byte",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("precision", byte_to_int(builder.use("precision_byte"))),
                        library.if_else(
                            library.and_(
                                builder.use("is_time"), library.less(library.int_(6), builder.use("precision"))
                            ),
                            [
                                version_error(
                                    "Field ",
                                    field_id,
                                    " has precision ",
                                    library.to_string(builder.use("precision")),
                                    ", but MariaDB's maximum for datetimes and times is 6",
                                )
                            ],
                            [
                                library.if_else(
                                    library.and_(
                                        builder.use("is_decimal"),
                                        library.or_(
                                            library.less(builder.use("precision"), library.int_(1)),
                                            library.less(library.int_(65), builder.use("precision")),
                                        ),
                                    ),
                                    [
                                        version_error(
                                            "Field ",
                                            field_id,
                                            " has precision ",
                                            library.to_string(builder.use("precision")),
                                            ", but MariaDB decimals have a precision from 1 to 65",
                                        )
                                    ],
                                    [
                                        library.if_(
                                            library.and_(
                                                library.not_(builder.use("is_time")),
                                                library.not_(builder.use("is_decimal")),
                                            ),
                                            version_error(
                                                "Field ",
                                                field_id,
                                                " has a precision but isn't a datetime, time, or decimal field",
                                            ),
                                        )
                                    ],
                                )
                            ],
                        ),
                    ),
                ),
            ),
            builder.match_of(
                builder.field(field_type, "scale"),
                "scale_byte",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("scale", byte_to_int(builder.use("scale_byte"))),
                        library.if_else(
                            library.not_(builder.use("is_decimal")),
                            [version_error("Field ", field_id, " has a scale but isn't a decimal field")],
                            [
                                builder.match_of(
                                    builder.field(field_type, "precision"),
                                    "scale_precision",
                                    None,
                                    (
                                        "some",
                                        library.if_(
                                            library.or_(
                                                library.less(library.int_(38), builder.use("scale")),
                                                library.less(
                                                    byte_to_int(builder.use("scale_precision")), builder.use("scale")
                                                ),
                                            ),
                                            version_error(
                                                "Field ",
                                                field_id,
                                                " has scale ",
                                                library.to_string(builder.use("scale")),
                                                ", but MariaDB decimal scales must be at most 38 and at most the"
                                                " precision",
                                            ),
                                        ),
                                    ),
                                    ("none", version_error("Field ", field_id, " has a scale but no precision")),
                                )
                            ],
                        ),
                    ),
                ),
            ),
            library.if_(
                builder.field(field_type, "auto_increment"),
                library.if_(
                    library.not_(library.is_tag(base, ["i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"])),
                    version_error("Field ", field_id, " is auto increment but isn't an integer field"),
                ),
                library.if_(
                    builder.field(field_type, "type", "opt"),
                    version_error("Field ", field_id, " is auto increment but optional"),
                ),
                library.if_(
                    library.is_some(builder.field(field_type, "default")),
                    version_error("Field ", field_id, " is auto increment but has a default"),
                ),
                library.push(builder.use("auto_fields"), field_id),
            ),
            builder.let(
                "variant_ok",
                library.match(
                    builder.field(field_type, "variant"),
                    "variant",
                    [
                        (
                            "some",
                            library.match(
                                builder.use("variant"),
                                "_",
                                [
                                    ("mediumint", library.is_tag(base, ["i32", "u32"])),
                                    ("year", library.is_tag(base, ["u16"])),
                                    (
                                        "timestamp",
                                        library.is_tag(
                                            base, [tag for tag, kind in TEMPORAL.items() if kind == "datetime"]
                                        ),
                                    ),
                                    ("char", library.is_tag(base, ["string"])),
                                    ("tiny_text", library.is_tag(base, ["string"])),
                                    ("text", library.is_tag(base, ["string"])),
                                    ("medium_text", library.is_tag(base, ["string"])),
                                    ("binary", library.is_tag(base, ["bytes"])),
                                    ("tiny_blob", library.is_tag(base, ["bytes"])),
                                    ("blob", library.is_tag(base, ["bytes"])),
                                    ("medium_blob", library.is_tag(base, ["bytes"])),
                                ],
                            ),
                        ),
                        ("none", library.true()),
                    ],
                ),
            ),
            library.if_(
                library.not_(builder.use("variant_ok")),
                version_error(
                    "Field ",
                    field_id,
                    " has variant ",
                    library.call("option_variant_debug", builder.field(field_type, "variant")),
                    " which doesn't match its type",
                ),
            ),
            builder.match_of(
                builder.field(field_type, "variant"),
                "length_variant",
                None,
                (
                    "some",
                    library.if_else(
                        library.is_tag(builder.use("length_variant"), ["char", "binary"]),
                        [
                            builder.match_of(
                                builder.field(field_type, "max_len"),
                                "max_length",
                                builder.sequence(),
                                (
                                    "some",
                                    library.if_(
                                        library.less(library.long(255), unsigned_to_long(builder.use("max_length"))),
                                        version_error(
                                            "Field ", field_id, " is fixed length, which MariaDB limits to 255"
                                        ),
                                    ),
                                ),
                            )
                        ],
                        [
                            library.if_(
                                library.is_some(builder.field(field_type, "max_len")),
                                version_error(
                                    "Field ",
                                    field_id,
                                    " has a max length, but its type (",
                                    library.call("option_variant_debug", builder.field(field_type, "variant")),
                                    ") doesn't take one",
                                ),
                            )
                        ],
                    ),
                ),
                (
                    "none",
                    library.if_(
                        library.and_(
                            library.is_some(builder.field(field_type, "max_len")),
                            library.not_(library.is_tag(base, ["string", "bytes"])),
                        ),
                        version_error("Field ", field_id, " has a max length but isn't a string or bytes field"),
                    ),
                ),
            ),
        ]

    def is_set_null(action, bind):
        return library.match(
            action, bind, [("some", library.is_tag(builder.use(bind), ["set_null"])), ("none", library.false())]
        )

    def key_fields(fields, what):
        return library.call(
            "key_fields",
            builder.tuple(library.argument_element(0), builder.use("table_path"), builder.use("table"), fields, what),
        )

    library.function(
        "validate_version",
        ("tup", "errs", ("list", "str"), "version"),
        None,
        lambda: [
            library.each(
                library.accessor(library.argument_element(2), "tables"),
                "table",
                builder.let(
                    "table_path",
                    library.call(
                        "path_push",
                        builder.tuple(
                            library.argument_element(1),
                            library.concatenate("Table ", library.accessor(builder.use("table"), "id")),
                        ),
                    ),
                ),
                builder.let("auto_fields", library.new_list("str")),
                library.each(library.accessor(builder.use("table"), "fields"), "field", *field_checks()),
                library.if_(
                    library.less(library.int_(1), library.length(builder.use("auto_fields"))),
                    builder.let("quoted", library.new_list("str")),
                    library.each(
                        builder.use("auto_fields"),
                        "auto_field",
                        library.push(builder.use("quoted"), library.concatenate('"', builder.use("auto_field"), '"')),
                    ),
                    version_error(
                        "MariaDB only allows one auto increment field per table, but this has [",
                        library.join(builder.use("quoted"), ", "),
                        "]",
                    ),
                ),
                builder.let("keyed_first", library.new_list("str")),
                library.each(
                    library.accessor(builder.use("table"), "constraints"),
                    "constraint",
                    builder.match_of(
                        library.accessor(builder.use("constraint"), "type"),
                        "constraint_type",
                        None,
                        (
                            "primary_key",
                            builder.sequence(
                                key_fields(
                                    builder.field(builder.use("constraint_type"), "fields"),
                                    library.concatenate(
                                        "primary key ", library.accessor(builder.use("constraint"), "id")
                                    ),
                                ),
                                library.if_(
                                    library.less(
                                        library.int_(0),
                                        library.length(builder.field(builder.use("constraint_type"), "fields")),
                                    ),
                                    library.push(
                                        builder.use("keyed_first"),
                                        library.get(
                                            builder.field(builder.use("constraint_type"), "fields"), library.int_(0)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "foreign_key",
                            builder.sequence(
                                builder.let("locals", library.new_list("str")),
                                library.each(
                                    builder.field(builder.use("constraint_type"), "fields"),
                                    "pair",
                                    library.push(builder.use("locals"), library.tuple_element(builder.use("pair"), 0)),
                                ),
                                key_fields(
                                    builder.use("locals"),
                                    library.concatenate(
                                        "foreign key ", library.accessor(builder.use("constraint"), "id")
                                    ),
                                ),
                                library.if_(
                                    library.or_(
                                        is_set_null(
                                            builder.field(builder.use("constraint_type"), "on_delete"),
                                            "on_delete_action",
                                        ),
                                        is_set_null(
                                            builder.field(builder.use("constraint_type"), "on_update"),
                                            "on_update_action",
                                        ),
                                    ),
                                    library.each(
                                        builder.use("locals"),
                                        "local_id",
                                        builder.match_of(
                                            find(
                                                library,
                                                library.accessor(builder.use("table"), "fields"),
                                                lambda element: library.accessor(element, "id"),
                                                builder.use("local_id"),
                                                "field",
                                            ),
                                            "local_field",
                                            builder.sequence(),
                                            (
                                                "some",
                                                library.if_(
                                                    library.not_(
                                                        builder.field(
                                                            library.accessor(builder.use("local_field"), "type"),
                                                            "type",
                                                            "opt",
                                                        )
                                                    ),
                                                    version_error(
                                                        "Foreign key ",
                                                        library.accessor(builder.use("constraint"), "id"),
                                                        " sets field ",
                                                        builder.use("local_id"),
                                                        " to null, but the field isn't optional",
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.match_of(
                                    find(
                                        library,
                                        library.accessor(library.argument_element(2), "tables"),
                                        lambda element: library.accessor(element, "id"),
                                        builder.field(builder.use("constraint_type"), "remote_table"),
                                        "table",
                                    ),
                                    "remote_table",
                                    builder.sequence(),
                                    (
                                        "some",
                                        library.each(
                                            builder.field(builder.use("constraint_type"), "fields"),
                                            "pair",
                                            builder.match_of(
                                                find(
                                                    library,
                                                    library.accessor(builder.use("remote_table"), "fields"),
                                                    lambda element: library.accessor(element, "id"),
                                                    library.tuple_element(builder.use("pair"), 1),
                                                    "field",
                                                ),
                                                "remote_field",
                                                builder.sequence(),
                                                (
                                                    "some",
                                                    library.if_(
                                                        library.call("field_unbounded", builder.use("remote_field")),
                                                        version_error(
                                                            "Foreign key ",
                                                            library.accessor(builder.use("constraint"), "id"),
                                                            " references field ",
                                                            builder.field(
                                                                builder.use("constraint_type"), "remote_table"
                                                            ),
                                                            ".",
                                                            library.tuple_element(builder.use("pair"), 1),
                                                            " which has no maximum length; MariaDB needs string and"
                                                            " bytes fields to have a maximum length (`max_len`) to be"
                                                            " used in keys",
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                library.each(
                    library.accessor(builder.use("table"), "indices"),
                    "index",
                    library.if_(
                        library.not_(library.accessor(builder.use("index"), "unique")),
                        key_fields(
                            library.accessor(builder.use("index"), "fields"),
                            library.concatenate("index ", library.accessor(builder.use("index"), "id")),
                        ),
                    ),
                    library.if_(
                        library.less(library.int_(0), library.length(library.accessor(builder.use("index"), "fields"))),
                        library.push(
                            builder.use("keyed_first"),
                            library.get(library.accessor(builder.use("index"), "fields"), library.int_(0)),
                        ),
                    ),
                ),
                library.each(
                    builder.use("auto_fields"),
                    "auto_field",
                    library.if_(
                        library.not_(
                            contains(
                                library, builder.use("keyed_first"), lambda element: element, builder.use("auto_field")
                            )
                        ),
                        version_error(
                            "MariaDB requires auto increment fields to be the first field in the primary key or an"
                            " index, but ",
                            builder.use("auto_field"),
                            " isn't",
                        ),
                    ),
                ),
            )
        ],
    )

    # ---- the statement hash (FNV-1a 64 over each statement and a zero byte, lower-case hex)

    FNV_OFFSET_HIGH = 0xCBF29CE4
    FNV_OFFSET_LOW = 0x84222325
    FNV_PRIME = 0x100000001B3

    def fnv_step(byte_long):
        return library.cell_set(
            "hash",
            module_builder.operator_mul(
                module_builder.operator_xor(library.cell_value("hash"), byte_long), library.long(FNV_PRIME)
            ),
        )

    library.function(
        "statements_hash",
        ("list", "str"),
        "str",
        lambda: [
            # built from halves: a 64-bit literal doesn't survive the module's number encoding
            library.cell(
                "hash",
                module_builder.operator_or(
                    module_builder.operator_shl(library.long(FNV_OFFSET_HIGH), library.long(32)),
                    library.long(FNV_OFFSET_LOW),
                ),
            ),
            library.each(
                builder.use("arg"),
                "statement",
                library.each(
                    builder.call(module_builder.eval_str_utf8(), builder.use("statement")),
                    "byte",
                    fnv_step(
                        module_builder.operator_and(
                            module_builder.as_(builder.use("byte"), module_builder.types_long()), library.long(255)
                        )
                    ),
                ),
                fnv_step(library.long(0)),
            ),
            builder.let("hex", builder.call(module_builder.eval_str_utf8(), builder.string("0123456789abcdef"))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.range_(
                library.int_(16),
                "i",
                builder.let(
                    "nibble",
                    module_builder.operator_and(
                        module_builder.operator_ushr(
                            library.cell_value("hash"),
                            module_builder.as_(
                                module_builder.operator_mul(
                                    library.sub(library.int_(15), builder.use("i")), library.int_(4)
                                ),
                                module_builder.types_long(),
                            ),
                        ),
                        library.long(15),
                    ),
                ),
                library.push(
                    builder.use("out"),
                    library.get(
                        builder.use("hex"),
                        builder.call_method(builder.use("nibble"), "wrap", module_builder.types_int()),
                    ),
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ],
    )

    # ---- migrate (the migration half of the crate's `generate`)

    library.record("migration_version", [("version", "long"), ("statements", ("list", "str")), ("hash", "str")])
    library.record(
        "migration",
        [
            ("initialize", ("list", "str")),
            ("lock", "str"),
            ("unlock", "str"),
            ("get_version", "str"),
            ("get_schema_version", "str"),
            ("set_step", "str"),
            ("set_version", "str"),
            ("versions", ("list", "migration_version")),
        ],
    )
    library.union("migration_res", [("ok", "migration"), ("err", ("list", "str"))])

    def err_one(message):
        return library.variant("migration_res", "err", library.new_list("str", message))

    library.function(
        "migrate",
        ("list", ("tup", "long", "version")),
        "migration_res",
        lambda: [
            library.if_(
                library.equal(library.length(builder.use("arg")), library.int_(0)),
                library.return_value(err_one(library.string("No versions provided"))),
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
                            err_one(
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
            library.cell("previous", library.none("version")),
            library.cell("previous_number", library.none("long")),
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
                    library.cell_value("previous_number"),
                    "previous_version_number",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.not_(
                                library.equal(
                                    builder.use("version_number"),
                                    library.add(builder.use("previous_version_number"), library.long(1)),
                                )
                            ),
                            library.call_method(
                                builder.use("errs"),
                                "err",
                                builder.tuple(
                                    builder.use("path"),
                                    library.concatenate(
                                        "Version numbers are not consecutive (",
                                        library.to_string(builder.use("previous_version_number")),
                                        " to ",
                                        library.to_string(builder.use("version_number")),
                                        ") - was an intermediate version deleted?",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                library.call(
                    "validate_version", builder.tuple(builder.use("errs"), builder.use("path"), builder.use("version"))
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
                        library.cell_value("previous"),
                        "previous_version",
                        [
                            (
                                "some",
                                library.some(
                                    ("list", "graph_entry"),
                                    library.call("to_migrate_nodes", builder.use("previous_version")),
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
                builder.let("statements", library.accessor(builder.use("state"), "statements")),
                library.push(
                    builder.use("versions"),
                    library.make_record(
                        "migration_version",
                        entry("version", builder.use("version_number")),
                        entry("statements", builder.use("statements")),
                        entry("hash", library.call("statements_hash", builder.use("statements"))),
                    ),
                ),
                library.cell_set("previous", library.some("version", builder.use("version"))),
                library.cell_set("previous_number", library.some("long", builder.use("version_number"))),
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
                                    "create table if not exists `__good_version` (`rid` int primary key, `version`"
                                    " bigint not null, `step` bigint not null, `hash` varchar(16) not null)"
                                ),
                                library.string(
                                    "insert into `__good_version` (`rid`, `version`, `step`, `hash`) values (0, -1, 0,"
                                    " '') on duplicate key update `rid` = `rid`"
                                ),
                            ),
                        ),
                        entry(
                            "lock",
                            library.string("select get_lock(concat('good_ormning_', md5(database())), 31536000)"),
                        ),
                        entry(
                            "unlock", library.string("select release_lock(concat('good_ormning_', md5(database())))")
                        ),
                        entry(
                            "get_version",
                            library.string("select `version`, `step`, `hash` from `__good_version` where `rid` = 0"),
                        ),
                        entry(
                            "get_schema_version",
                            library.string("select `version` from `__good_version` where `rid` = 0"),
                        ),
                        entry(
                            "set_step",
                            library.string("update `__good_version` set `step` = ?, `hash` = ? where `rid` = 0"),
                        ),
                        entry(
                            "set_version",
                            library.string(
                                "update `__good_version` set `version` = ?, `step` = 0, `hash` = '' where `rid` = 0"
                            ),
                        ),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
