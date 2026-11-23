"""good-ormning-pg.atz, migration part: the node operations of `pg/graph/*.rs` and `migrate`, the migration half of
the crate's `generate` (good-ormning's `pg/mod.rs`)."""

from ..eco_mb import entry
from . import migrate_common
from .common import find
from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_FIELD, GRAPH_ID_INDEX, GRAPH_ID_TABLE, SEPARATOR, graph_id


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

    def tokens_push(tokens, piece):
        return library.m(tokens, "s", library.s(piece) if isinstance(piece, str) else piece)

    def tokens_push_identifier(tokens, identifier):
        return library.m(tokens, "id", identifier)

    def constraint_body(tokens, constraint_type, local_of, remote_of):
        """`primary key ( .. )` / `foreign key ( .. ) references "remote" ( .. )` into the tokens `tokens`;
        `local_of(key)` the SQL name of a field of the constraint's table, `remote_of(remote_table, key)` of the remote
        one."""
        return builder.match_of(
            constraint_type,
            "ct",
            None,
            (
                "primary_key",
                builder.sequence(
                    tokens_push(tokens, "primary key ("),
                    migrate_common.comma_identifiers(
                        library, tokens, builder.field(builder.use("ct"), "fields"), "pf", local_of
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
                        builder.field(builder.use("ct"), "fields"),
                        "lf",
                        lambda pair: local_of(library.tuple_element(pair, 0)),
                    ),
                    tokens_push(tokens, ") references"),
                    tokens_push_identifier(
                        tokens,
                        builder.call_method(
                            context_field("table_sql_names"), "get", builder.field(builder.use("ct"), "remote_table")
                        ),
                    ),
                    tokens_push(tokens, "("),
                    builder.let(
                        "remote", table_of(context_field("version"), builder.field(builder.use("ct"), "remote_table"))
                    ),
                    migrate_common.comma_identifiers(
                        library,
                        tokens,
                        builder.field(builder.use("ct"), "fields"),
                        "rf",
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
            "rx",
            [("foreign_key", library.not_(library.eq(builder.field(builder.use("rx"), "remote_table"), table_id)))],
            library.false(),
        )

    # ---- table

    def table_create():
        node = library.a(1)
        definition = library.g(node, "def")
        return [
            builder.let("t", new_tokens()),
            tokens_push(builder.use("t"), "create table"),
            tokens_push_identifier(builder.use("t"), library.g(definition, "id")),
            tokens_push(builder.use("t"), "("),
            library.cell("first", library.true()),
            library.each(
                library.g(definition, "fields"),
                "f",
                library.if_(library.not_(library.cv("first")), tokens_push(builder.use("t"), ",")),
                library.cset("first", library.false()),
                tokens_push_identifier(builder.use("t"), library.g(builder.use("f"), "id")),
                tokens_push(
                    builder.use("t"),
                    library.call(
                        "to_sql_type", builder.field(library.g(builder.use("f"), "type"), "type", "type", "type")
                    ),
                ),
                library.if_(
                    library.not_(builder.field(library.g(builder.use("f"), "type"), "type", "opt")),
                    tokens_push(builder.use("t"), "not null"),
                ),
            ),
            library.each(
                library.g(node, "constraints"),
                "c",
                # Foreign keys to other tables are added separately, after the remote table is created
                library.if_(
                    library.not_(remote_elsewhere(library.g(builder.use("c"), "type"), library.g(node, "table_id"))),
                    library.if_(library.not_(library.cv("first")), tokens_push(builder.use("t"), ",")),
                    library.cset("first", library.false()),
                    tokens_push(builder.use("t"), "constraint"),
                    tokens_push_identifier(builder.use("t"), library.g(builder.use("c"), "id")),
                    constraint_body(
                        builder.use("t"),
                        library.g(builder.use("c"), "type"),
                        lambda key: library.g(field_of(definition, key), "id"),
                        lambda remote_table, key: library.g(field_of(remote_table, key), "id"),
                    ),
                ),
            ),
            tokens_push(builder.use("t"), ")"),
            push_statement(builder.use("t")),
            library.each(
                library.g(node, "indices"),
                "ix",
                builder.let("it", new_tokens()),
                tokens_push(builder.use("it"), "create"),
                library.if_(library.g(builder.use("ix"), "unique"), tokens_push(builder.use("it"), "unique")),
                tokens_push(builder.use("it"), "index"),
                tokens_push_identifier(builder.use("it"), library.g(builder.use("ix"), "id")),
                tokens_push(builder.use("it"), "on"),
                tokens_push_identifier(builder.use("it"), library.g(definition, "id")),
                tokens_push(builder.use("it"), "("),
                migrate_common.comma_identifiers(
                    library,
                    builder.use("it"),
                    library.g(builder.use("ix"), "fields"),
                    "xf",
                    lambda key: library.g(field_of(definition, key), "id"),
                ),
                tokens_push(builder.use("it"), ")"),
                push_statement(builder.use("it")),
            ),
        ]

    library.func("table_create", ("tup", "migrate_context", "node_table"), None, table_create)

    # ---- field

    def field_create():
        node = library.a(1)
        definition = builder.field(node, "def")
        field_type = library.g(definition, "type")
        return [
            builder.let(
                "path",
                library.new_list("str", library.cat(builder.field(node, "table_id"), ".", library.g(definition, "id"))),
            ),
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
            tokens_push(builder.use("t"), "alter table"),
            tokens_push_identifier(builder.use("t"), builder.field(node, "table_id")),
            tokens_push(builder.use("t"), "add column"),
            tokens_push_identifier(builder.use("t"), library.g(definition, "id")),
            tokens_push(
                builder.use("t"), library.call("to_sql_type", builder.field(field_type, "type", "type", "type"))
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
                            tokens_push(builder.use("t"), "not null default"),
                            tokens_push(
                                builder.use("t"),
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
                    ("id", library.g(definition, "id")),
                    "drop default",
                ),
            ),
        ]

    library.func("field_create", ("tup", "migrate_context", "node_field"), None, field_create)

    def field_update():
        node, old_node = library.a(1), library.a(2)
        table_id = builder.field(node, "table_id")
        field_id = library.g(builder.field(node, "def"), "id")
        type_ = builder.field(library.g(builder.field(node, "def"), "type"), "type")
        old_type = builder.field(library.g(builder.field(old_node, "def"), "type"), "type")
        return [
            library.if_(
                library.not_(library.eq(field_id, library.g(builder.field(old_node, "def"), "id"))),
                migrate_common.statement(
                    library,
                    push_statement,
                    "alter table",
                    ("id", table_id),
                    "rename column",
                    ("id", library.g(builder.field(old_node, "def"), "id")),
                    "to",
                    ("id", field_id),
                ),
            ),
            library.ifel(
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

    library.func("field_update", ("tup", "migrate_context", "node_field", "node_field"), None, field_update)

    # ---- index

    library.func(
        "index_create",
        ("tup", "migrate_context", "node_index"),
        None,
        lambda: [
            builder.let("d", builder.field(library.a(1), "def")),
            builder.let("t", new_tokens()),
            tokens_push(builder.use("t"), "create"),
            library.if_(library.g(builder.use("d"), "unique"), tokens_push(builder.use("t"), "unique")),
            tokens_push(builder.use("t"), "index"),
            tokens_push_identifier(builder.use("t"), library.g(builder.use("d"), "id")),
            tokens_push(builder.use("t"), "on"),
            tokens_push_identifier(builder.use("t"), builder.field(library.a(1), "table_id")),
            tokens_push(builder.use("t"), "("),
            builder.let("tbl", table_of(context_field("version"), builder.field(library.a(1), "table_id"))),
            migrate_common.comma_identifiers(
                library,
                builder.use("t"),
                library.g(builder.use("d"), "fields"),
                "xf",
                lambda key: library.g(field_of(builder.use("tbl"), key), "id"),
            ),
            tokens_push(builder.use("t"), ")"),
            push_statement(builder.use("t")),
        ],
    )

    # ---- constraint

    library.func(
        "constraint_create",
        ("tup", "migrate_context", "node_constraint"),
        None,
        lambda: [
            builder.let("tbl", table_of(context_field("version"), builder.field(library.a(1), "table_id"))),
            builder.let("t", new_tokens()),
            tokens_push(builder.use("t"), "alter table"),
            tokens_push_identifier(builder.use("t"), builder.field(library.a(1), "table_id")),
            tokens_push(builder.use("t"), "add constraint"),
            tokens_push_identifier(builder.use("t"), library.g(builder.field(library.a(1), "def"), "id")),
            constraint_body(
                builder.use("t"),
                library.g(builder.field(library.a(1), "def"), "type"),
                lambda key: library.g(field_of(builder.use("tbl"), key), "id"),
                lambda remote_table, key: library.g(field_of(remote_table, key), "id"),
            ),
            push_statement(builder.use("t")),
        ],
    )

    # ---- dispatch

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
                    ("constraint", library.call("constraint_create", builder.tuple(library.a(0), builder.use("n")))),
                ],
            )
        ],
    )

    def node_id(node):
        return library.g(builder.field(node, "def"), "id")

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
                        migrate_common.statement(
                            library,
                            push_statement,
                            "alter table",
                            ("id", builder.field(builder.use("n"), "table_id")),
                            "drop column",
                            ("id", node_id(builder.use("n"))),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.statement(
                            library, push_statement, "drop index", ("id", node_id(builder.use("n")))
                        ),
                    ),
                    (
                        "constraint",
                        migrate_common.statement(
                            library,
                            push_statement,
                            "alter table",
                            ("id", builder.field(builder.use("n"), "table_id")),
                            "drop constraint",
                            ("id", node_id(builder.use("n"))),
                        ),
                    ),
                ],
            )
        ],
    )

    def update_case(kind, body):
        return (kind, library.match(library.a(2), "o", [(kind, body)], library.panic("update across node kinds")))

    library.func(
        "node_update",
        ("tup", "migrate_context", "node", "node"),
        None,
        lambda: [
            library.match(
                library.a(1),
                "n",
                [
                    update_case(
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
                    ),
                    update_case(
                        "field",
                        library.call("field_update", builder.tuple(library.a(0), builder.use("n"), builder.use("o"))),
                    ),
                    update_case(
                        "index",
                        library.if_(
                            library.not_(library.eq(node_id(builder.use("n")), node_id(builder.use("o")))),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter index",
                                ("id", node_id(builder.use("o"))),
                                "rename to",
                                ("id", node_id(builder.use("n"))),
                            ),
                        ),
                    ),
                    update_case(
                        "constraint",
                        library.if_(
                            library.not_(library.eq(node_id(builder.use("n")), node_id(builder.use("o")))),
                            migrate_common.statement(
                                library,
                                push_statement,
                                "alter table",
                                ("id", builder.field(builder.use("n"), "table_id")),
                                "rename constraint",
                                ("id", node_id(builder.use("o"))),
                                "to",
                                ("id", node_id(builder.use("n"))),
                            ),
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

    def changed(left, right):
        return library.not_(library.eq(left, right))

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
                                    changed(
                                        library.g(library.g(builder.use("o"), "def"), "id"),
                                        library.g(library.g(builder.use("n"), "def"), "id"),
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
                                                changed(
                                                    library.g(builder.field(builder.use("n"), "def"), "id"),
                                                    library.g(builder.field(builder.use("o"), "def"), "id"),
                                                ),
                                                changed(
                                                    builder.field(builder.use("n"), "table_id"),
                                                    builder.field(builder.use("o"), "table_id"),
                                                ),
                                                changed(
                                                    builder.field(builder.use("t"), "opt"),
                                                    builder.field(builder.use("ot"), "opt"),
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
                                library.cond(
                                    library.or_(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        changed(
                                            library.g(builder.field(builder.use("n"), "def"), "unique"),
                                            library.g(builder.field(builder.use("o"), "def"), "unique"),
                                        ),
                                        library.not_(
                                            strings_equal(
                                                builder.field(builder.use("n"), "fields_old_ids"),
                                                library.g(builder.field(builder.use("o"), "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    comparison("recreate"),
                                    library.cond(
                                        changed(
                                            library.g(builder.field(builder.use("n"), "def"), "id"),
                                            library.g(builder.field(builder.use("o"), "def"), "id"),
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
                                        library.block_value(
                                            library.each(
                                                builder.field(builder.use("n"), "remote_keys"),
                                                "rk",
                                                library.if_(
                                                    builder.call_method(library.a(2), "has", builder.use("rk")),
                                                    library.ret(comparison("recreate")),
                                                ),
                                            ),
                                            library.false(),
                                        ),
                                    ),
                                    comparison("recreate"),
                                    library.cond(
                                        changed(
                                            library.g(builder.field(builder.use("n"), "def"), "id"),
                                            library.g(builder.field(builder.use("o"), "def"), "id"),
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
        return library.eq(builder.field(payload, "table_id"), library.g(builder.use("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra, guard=None):
            condition = same_table(builder.use("x"))
            if guard is not None:
                condition = library.and_(condition, guard)
            return (
                kind,
                library.cond(
                    condition, library.block_value(*extra, library.none("node")), library.some("node", library.a(1))
                ),
            )

        # Foreign keys to other tables are added (dropped) separately, after (before) the remote table is created
        # (dropped)
        own_constraint = library.not_(
            remote_elsewhere(
                library.g(builder.field(builder.use("x"), "def"), "type"), library.g(builder.use("root"), "table_id")
            )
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
                own_constraint,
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

    def scope(node):
        return library.cond(
            library.a(1),
            builder.field(node, "table_id"),
            library.option_or(builder.field(node, "table_renamed_from"), "trf", builder.field(node, "table_id")),
        )

    # SqlName: Column(scope, id) "c", Constraint(scope, id) "k", Relation(id) "r", Table(id) "t"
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
                                    scope(builder.use("n")),
                                    SEPARATOR,
                                    library.g(builder.field(builder.use("n"), "def"), "id"),
                                ),
                            ),
                        ),
                        (
                            "constraint",
                            library.block_value(
                                builder.let("cid", library.g(builder.field(builder.use("n"), "def"), "id")),
                                builder.let(
                                    "names",
                                    library.new_list(
                                        "str",
                                        library.cat(
                                            "k", SEPARATOR, scope(builder.use("n")), SEPARATOR, builder.use("cid")
                                        ),
                                    ),
                                ),
                                library.if_(
                                    library.is_tag(
                                        library.g(builder.field(builder.use("n"), "def"), "type"), ["primary_key"]
                                    ),
                                    library.push(builder.use("names"), library.cat("r", SEPARATOR, builder.use("cid"))),
                                ),
                                builder.use("names"),
                            ),
                        ),
                        (
                            "index",
                            library.new_list(
                                "str",
                                library.cat("r", SEPARATOR, library.g(builder.field(builder.use("n"), "def"), "id")),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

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
                        entry("set_version", library.s("update __good_version set version = $1")),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
