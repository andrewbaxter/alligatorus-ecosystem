"""good-ormning-mariadb.atz, migration part: the node operations of `mariadb/graph/*.rs` and `migrate`, the migration
half of the crate's `generate` (good-ormning's `mariadb/mod.rs`: the per-version field/key checks, the graph
migration, the statement hash that lets an interrupted migration resume, the version table SQL)."""

from ..eco_mb import entry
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
        return library.m(tokens, "s", library.s(text) if isinstance(text, str) else text)

    def tokens_push_identifier(tokens, identifier):
        return library.m(tokens, "id", identifier)

    def context_field(field):
        return library.g(library.a(0), field)

    def one(text):
        """A clause list holding the single clause `text`."""
        return library.new_list(("list", "str"), library.new_list("str", text))

    def foreign_key_actions(tokens, foreign_key):
        out = []
        for which, clause in [("on_delete", "on delete"), ("on_update", "on update")]:
            out.append(
                builder.match_of(
                    builder.field(foreign_key, which),
                    "act_" + which,
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(
                            tokens_push(tokens, clause),
                            tokens_push(tokens, library.call("foreign_key_action_sql", builder.use("act_" + which))),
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
                library, tokens, builder.field(foreign_key, "fields"), "lf", lambda pair: library.tuple_element(pair, 0)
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
                library, tokens, builder.field(foreign_key, "fields"), "rf", lambda pair: library.tuple_element(pair, 1)
            ),
            tokens_push(tokens, ")"),
            foreign_key_actions(tokens, foreign_key),
        )

    # ---- field

    library.func(
        "column_definition",
        ("tup", "migrate_context", "str", "field"),
        "str",
        lambda: [
            builder.let("path", library.new_list("str", library.cat(library.a(1), ".", library.g(library.a(2), "id")))),
            builder.let("ft", library.g(library.a(2), "type")),
            builder.let("out", new_tokens()),
            tokens_push(builder.use("out"), library.call("to_sql_type", builder.use("ft"))),
            library.ifel(
                builder.field(builder.use("ft"), "type", "opt"),
                [tokens_push(builder.use("out"), "null")],
                [tokens_push(builder.use("out"), "not null")],
            ),
            builder.match_of(
                builder.field(builder.use("ft"), "default"),
                "d",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let(
                            "dsql",
                            library.call(
                                "migration_default_sql",
                                builder.tuple(
                                    library.a(0), builder.use("path"), library.a(1), library.a(2), builder.use("d")
                                ),
                            ),
                        ),
                        tokens_push(builder.use("out"), "default ("),
                        tokens_push(builder.use("out"), builder.use("dsql")),
                        tokens_push(builder.use("out"), ")"),
                    ),
                ),
            ),
            library.ret(library.m(builder.use("out"), "text")),
        ],
    )

    def option_equal(left, right, name, equal):
        return library.match(
            left,
            name + "a",
            [
                (
                    "some",
                    library.match(
                        right,
                        name + "b",
                        [("some", equal(builder.use(name + "a"), builder.use(name + "b"))), ("none", library.false())],
                    ),
                ),
                ("none", library.is_tag(right, ["none"])),
            ],
        )

    def variant_equal(left, right):
        from .mariadb_schema import VARIANTS

        return library.match(left, "_", [(variant, library.is_tag(right, [variant])) for variant in VARIANTS])

    library.func(
        "column_changed",
        ("tup", "node_field", "node_field"),
        "bool",
        lambda: [
            builder.let("t", library.g(builder.field(library.a(0), "def"), "type")),
            builder.let("ot", library.g(builder.field(library.a(1), "def"), "type")),
            library.ret(
                library.or_(
                    library.not_(
                        library.eq(
                            builder.field(builder.use("t"), "type", "opt"),
                            builder.field(builder.use("ot"), "type", "opt"),
                        )
                    ),
                    library.not_(
                        library.call(
                            "primitive_equal",
                            builder.tuple(
                                builder.field(builder.use("t"), "type", "type", "type"),
                                builder.field(builder.use("ot"), "type", "type", "type"),
                            ),
                        )
                    ),
                    library.not_(
                        library.eq(
                            builder.field(builder.use("t"), "auto_increment"),
                            builder.field(builder.use("ot"), "auto_increment"),
                        )
                    ),
                    library.not_(
                        library.call(
                            "option_expr_equal",
                            builder.tuple(
                                builder.field(builder.use("t"), "default"), builder.field(builder.use("ot"), "default")
                            ),
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("t"), "max_len"),
                            builder.field(builder.use("ot"), "max_len"),
                            "ml",
                            library.eq,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("t"), "precision"),
                            builder.field(builder.use("ot"), "precision"),
                            "pr",
                            library.eq,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("t"), "scale"),
                            builder.field(builder.use("ot"), "scale"),
                            "sc",
                            library.eq,
                        )
                    ),
                    library.not_(
                        option_equal(
                            builder.field(builder.use("t"), "variant"),
                            builder.field(builder.use("ot"), "variant"),
                            "va",
                            variant_equal,
                        )
                    ),
                )
            ),
        ],
    )

    def def_id(node):
        return library.g(builder.field(node, "def"), "id")

    library.func(
        "field_create_clauses",
        ("tup", "migrate_context", "node_field"),
        CLAUSES,
        lambda: [
            builder.let(
                "definition",
                library.call(
                    "column_definition",
                    builder.tuple(
                        library.a(0), builder.field(library.a(1), "table_id"), builder.field(library.a(1), "def")
                    ),
                ),
            ),
            builder.let("c", new_tokens()),
            tokens_push(builder.use("c"), "add column if not exists"),
            tokens_push_identifier(builder.use("c"), def_id(library.a(1))),
            tokens_push(builder.use("c"), builder.use("definition")),
            library.ret(one(library.m(builder.use("c"), "text"))),
        ],
    )
    library.func(
        "field_delete_clauses",
        "node_field",
        CLAUSES,
        lambda: [
            builder.let("c", new_tokens()),
            tokens_push(builder.use("c"), "drop column if exists"),
            tokens_push_identifier(builder.use("c"), def_id(builder.use("arg"))),
            library.ret(one(library.m(builder.use("c"), "text"))),
        ],
    )
    library.func(
        "field_update_clauses",
        ("tup", "migrate_context", "node_field", "node_field", "bool"),
        CLAUSES,
        lambda: [
            builder.let("new", library.a(1)),
            builder.let("old", library.a(2)),
            builder.let("renamed", library.not_(library.eq(def_id(builder.use("new")), def_id(builder.use("old"))))),
            builder.let(
                "changed", library.call("column_changed", builder.tuple(builder.use("new"), builder.use("old")))
            ),
            builder.let("out", library.new_list(("list", "str"))),
            library.if_(
                library.and_(library.a(3), builder.use("renamed"), builder.use("changed")),
                builder.let(
                    "definition",
                    library.call(
                        "column_definition",
                        builder.tuple(
                            library.a(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("c", new_tokens()),
                tokens_push(builder.use("c"), "change column if exists"),
                tokens_push_identifier(builder.use("c"), def_id(builder.use("old"))),
                tokens_push_identifier(builder.use("c"), def_id(builder.use("new"))),
                tokens_push(builder.use("c"), builder.use("definition")),
                library.push(builder.use("out"), library.new_list("str", library.m(builder.use("c"), "text"))),
                library.ret(builder.use("out")),
            ),
            library.if_(
                builder.use("renamed"),
                builder.let("c", new_tokens()),
                tokens_push(builder.use("c"), "rename column if exists"),
                tokens_push_identifier(builder.use("c"), def_id(builder.use("old"))),
                tokens_push(builder.use("c"), "to"),
                tokens_push_identifier(builder.use("c"), def_id(builder.use("new"))),
                library.push(builder.use("out"), library.new_list("str", library.m(builder.use("c"), "text"))),
            ),
            library.if_(
                builder.use("changed"),
                builder.let(
                    "definition",
                    library.call(
                        "column_definition",
                        builder.tuple(
                            library.a(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("c", new_tokens()),
                tokens_push(builder.use("c"), "modify column if exists"),
                tokens_push_identifier(builder.use("c"), def_id(builder.use("new"))),
                tokens_push(builder.use("c"), builder.use("definition")),
                library.push(builder.use("out"), library.new_list("str", library.m(builder.use("c"), "text"))),
            ),
            library.ret(builder.use("out")),
        ],
    )

    # ---- index

    library.func(
        "index_create_clauses",
        ("tup", "migrate_context", "node_index", "bool"),
        CLAUSES,
        lambda: [
            builder.let("d", builder.field(library.a(1), "def")),
            builder.let("out", library.new_list("str")),
            library.if_(
                library.a(2),
                builder.let("drop", new_tokens()),
                tokens_push(builder.use("drop"), "drop index if exists"),
                tokens_push_identifier(builder.use("drop"), library.g(builder.use("d"), "id")),
                library.push(builder.use("out"), library.m(builder.use("drop"), "text")),
            ),
            builder.let("c", new_tokens()),
            tokens_push(builder.use("c"), "add"),
            library.if_(library.g(builder.use("d"), "unique"), tokens_push(builder.use("c"), "unique")),
            tokens_push(builder.use("c"), "index"),
            library.if_(library.not_(library.a(2)), tokens_push(builder.use("c"), "if not exists")),
            tokens_push_identifier(builder.use("c"), library.g(builder.use("d"), "id")),
            tokens_push(builder.use("c"), "("),
            migrate_common.comma_identifiers(
                library, builder.use("c"), library.g(builder.use("d"), "fields"), "xf", lambda field_id: field_id
            ),
            tokens_push(builder.use("c"), ")"),
            library.push(builder.use("out"), library.m(builder.use("c"), "text")),
            library.ret(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.func(
        "index_delete_clauses",
        "node_index",
        CLAUSES,
        lambda: [
            builder.let("c", new_tokens()),
            tokens_push(builder.use("c"), "drop index if exists"),
            tokens_push_identifier(builder.use("c"), def_id(builder.use("arg"))),
            library.ret(one(library.m(builder.use("c"), "text"))),
        ],
    )
    library.func(
        "index_update_clauses",
        ("tup", "node_index", "node_index"),
        CLAUSES,
        lambda: [
            library.if_(
                library.eq(def_id(library.a(0)), def_id(library.a(1))), library.ret(library.new_list(("list", "str")))
            ),
            builder.let("c", new_tokens()),
            tokens_push(builder.use("c"), "rename index if exists"),
            tokens_push_identifier(builder.use("c"), def_id(library.a(1))),
            tokens_push(builder.use("c"), "to"),
            tokens_push_identifier(builder.use("c"), def_id(library.a(0))),
            library.ret(one(library.m(builder.use("c"), "text"))),
        ],
    )

    # ---- constraint

    library.func(
        "constraint_create_clauses",
        ("tup", "migrate_context", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            builder.let("d", builder.field(library.a(1), "def")),
            builder.let("out", library.new_list("str")),
            builder.let("c", new_tokens()),
            builder.match_of(
                library.g(builder.use("d"), "type"),
                "ct",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("drop", new_tokens()),
                        tokens_push(builder.use("drop"), "drop index if exists"),
                        tokens_push_identifier(builder.use("drop"), library.s("PRIMARY")),
                        library.push(builder.use("out"), library.m(builder.use("drop"), "text")),
                        tokens_push(builder.use("c"), "add primary key ("),
                        migrate_common.comma_identifiers(
                            library,
                            builder.use("c"),
                            builder.field(builder.use("ct"), "fields"),
                            "pf",
                            lambda field_id: field_id,
                        ),
                        tokens_push(builder.use("c"), ")"),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        library.if_(
                            library.a(2),
                            builder.let("drop", new_tokens()),
                            tokens_push(builder.use("drop"), "drop foreign key if exists"),
                            tokens_push_identifier(builder.use("drop"), library.g(builder.use("d"), "id")),
                            library.push(builder.use("out"), library.m(builder.use("drop"), "text")),
                        ),
                        tokens_push(builder.use("c"), "add constraint"),
                        tokens_push_identifier(builder.use("c"), library.g(builder.use("d"), "id")),
                        tokens_push(builder.use("c"), "foreign key"),
                        library.if_(library.not_(library.a(2)), tokens_push(builder.use("c"), "if not exists")),
                        foreign_key_references(builder.use("c"), builder.use("ct")),
                    ),
                ),
            ),
            library.push(builder.use("out"), library.m(builder.use("c"), "text")),
            library.ret(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.func(
        "constraint_delete_clauses",
        "node_constraint",
        CLAUSES,
        lambda: [
            builder.let("out", library.new_list("str")),
            builder.match_of(
                library.g(builder.field(builder.use("arg"), "def"), "type"),
                "_",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("c", new_tokens()),
                        tokens_push(builder.use("c"), "drop index if exists"),
                        tokens_push_identifier(builder.use("c"), library.s("PRIMARY")),
                        library.push(builder.use("out"), library.m(builder.use("c"), "text")),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        builder.let("c", new_tokens()),
                        tokens_push(builder.use("c"), "drop foreign key if exists"),
                        tokens_push_identifier(builder.use("c"), def_id(builder.use("arg"))),
                        library.push(builder.use("out"), library.m(builder.use("c"), "text")),
                        builder.let("c2", new_tokens()),
                        tokens_push(builder.use("c2"), "drop index if exists"),
                        tokens_push_identifier(builder.use("c2"), def_id(builder.use("arg"))),
                        library.push(builder.use("out"), library.m(builder.use("c2"), "text")),
                    ),
                ),
            ),
            library.ret(library.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    library.func(
        "constraint_update_clauses",
        ("tup", "migrate_context", "node_constraint", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            library.if_(
                library.eq(def_id(library.a(1)), def_id(library.a(2))), library.ret(library.new_list(("list", "str")))
            ),
            library.ret(
                library.match(
                    library.g(builder.field(library.a(1), "def"), "type"),
                    "_",
                    [
                        ("primary_key", library.new_list(("list", "str"))),
                        (
                            "foreign_key",
                            library.block_value(
                                builder.let("out", library.new_list(("list", "str"))),
                                library.each(
                                    library.call("constraint_delete_clauses", library.a(2)),
                                    "x",
                                    library.push(builder.use("out"), builder.use("x")),
                                ),
                                library.each(
                                    library.call(
                                        "constraint_create_clauses",
                                        builder.tuple(library.a(0), library.a(1), library.a(3)),
                                    ),
                                    "x",
                                    library.push(builder.use("out"), builder.use("x")),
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
        node = library.a(1)
        definition = library.g(node, "def")
        tokens = builder.use("t")
        return [
            builder.let("t", new_tokens()),
            tokens_push(tokens, "create table if not exists"),
            tokens_push_identifier(tokens, library.g(definition, "id")),
            tokens_push(tokens, "("),
            library.cell("first", library.true()),
            library.each(
                library.g(definition, "fields"),
                "f",
                library.if_(library.not_(library.cv("first")), tokens_push(tokens, ",")),
                library.cset("first", library.false()),
                tokens_push_identifier(tokens, library.g(builder.use("f"), "id")),
                tokens_push(
                    tokens,
                    library.call(
                        "column_definition", builder.tuple(library.a(0), library.g(node, "table_id"), builder.use("f"))
                    ),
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
                            "fkc",
                            builder.sequence(),
                            (
                                "foreign_key",
                                library.if_(
                                    library.not_(
                                        library.eq(
                                            builder.field(builder.use("fkc"), "remote_table"),
                                            library.g(node, "table_id"),
                                        )
                                    ),
                                    builder.module_builder.return_label("cl"),
                                ),
                            ),
                        ),
                        library.if_(library.not_(library.cv("first")), tokens_push(tokens, ",")),
                        library.cset("first", library.false()),
                        builder.match_of(
                            library.g(builder.use("c"), "type"),
                            "ct",
                            None,
                            (
                                "primary_key",
                                builder.sequence(
                                    tokens_push(tokens, "primary key ("),
                                    migrate_common.comma_identifiers(
                                        library,
                                        tokens,
                                        builder.field(builder.use("ct"), "fields"),
                                        "pf",
                                        lambda field_id: field_id,
                                    ),
                                    tokens_push(tokens, ")"),
                                ),
                            ),
                            (
                                "foreign_key",
                                builder.sequence(
                                    tokens_push(tokens, "constraint"),
                                    tokens_push_identifier(tokens, library.g(builder.use("c"), "id")),
                                    tokens_push(tokens, "foreign key"),
                                    foreign_key_references(tokens, builder.use("ct")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.each(
                library.g(node, "indices"),
                "ix",
                library.if_(library.not_(library.cv("first")), tokens_push(tokens, ",")),
                library.cset("first", library.false()),
                library.if_(library.g(builder.use("ix"), "unique"), tokens_push(tokens, "unique")),
                tokens_push(tokens, "index"),
                tokens_push_identifier(tokens, library.g(builder.use("ix"), "id")),
                tokens_push(tokens, "("),
                migrate_common.comma_identifiers(
                    library, tokens, library.g(builder.use("ix"), "fields"), "xf", lambda field_id: field_id
                ),
                tokens_push(tokens, ")"),
            ),
            tokens_push(tokens, ")"),
            library.push(context_field("statements"), library.m(tokens, "text")),
        ]

    library.func("table_create", ("tup", "migrate_context", "node_table"), None, table_create)
    library.func(
        "table_delete",
        ("tup", "migrate_context", "node_table"),
        None,
        lambda: [
            builder.let("t", new_tokens()),
            tokens_push(builder.use("t"), "drop table if exists"),
            tokens_push_identifier(builder.use("t"), library.g(library.g(library.a(1), "def"), "id")),
            library.push(context_field("statements"), library.m(builder.use("t"), "text")),
        ],
    )
    library.func(
        "table_update",
        ("tup", "migrate_context", "node_table", "node_table"),
        None,
        lambda: [
            library.if_(
                library.not_(
                    library.eq(
                        library.g(library.g(library.a(2), "def"), "id"), library.g(library.g(library.a(1), "def"), "id")
                    )
                ),
                builder.let("t", new_tokens()),
                tokens_push(builder.use("t"), "rename table if exists"),
                tokens_push_identifier(builder.use("t"), library.g(library.g(library.a(2), "def"), "id")),
                tokens_push(builder.use("t"), "to"),
                tokens_push_identifier(builder.use("t"), library.g(library.g(library.a(1), "def"), "id")),
                library.push(context_field("statements"), library.m(builder.use("t"), "text")),
            )
        ],
    )

    # ---- apply

    def child_description(kind, node):
        return library.cat(kind + " ", builder.field(node, "table_id"), ".", def_id(node))

    library.func(
        "rename_pair",
        ("tup", "node", "node"),
        ("opt", ("tup", "str", "str")),
        lambda: [
            library.ret(
                library.match(
                    library.a(0),
                    "nw",
                    [
                        (
                            kind,
                            library.match(
                                library.a(1),
                                "od",
                                [
                                    (
                                        kind,
                                        library.some(
                                            ("tup", "str", "str"),
                                            builder.tuple(
                                                (
                                                    library.cat(
                                                        "table ", library.g(library.g(builder.use("od"), "def"), "id")
                                                    )
                                                    if kind == "table"
                                                    else child_description(label, builder.use("od"))
                                                ),
                                                (
                                                    library.cat(
                                                        "table ", library.g(library.g(builder.use("nw"), "def"), "id")
                                                    )
                                                    if kind == "table"
                                                    else child_description(label, builder.use("nw"))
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
            "dn",
            [
                ("table", library.cat("table ", library.g(library.g(builder.use("dn"), "def"), "id"))),
                ("field", child_description("field", builder.use("dn"))),
                ("constraint", child_description("constraint", builder.use("dn"))),
                ("index", child_description("index", builder.use("dn"))),
            ],
        )

    no_table = lambda: builder.tuple(library.s(""), library.new_list(("list", "str")))  # noqa: E731

    library.func(
        "op_clauses",
        ("tup", "migrate_context", "op", "bool"),
        ("tup", "str", CLAUSES),
        lambda: [
            library.ret(
                library.match(
                    library.a(1),
                    "o",
                    [
                        (
                            "create",
                            library.match(
                                builder.use("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call(
                                                "field_create_clauses", builder.tuple(library.a(0), builder.use("x"))
                                            ),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call(
                                                "index_create_clauses",
                                                builder.tuple(library.a(0), builder.use("x"), library.a(2)),
                                            ),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call(
                                                "constraint_create_clauses",
                                                builder.tuple(library.a(0), builder.use("x"), library.a(2)),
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
                                builder.use("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call("field_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call("index_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            library.call("constraint_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "update",
                            library.match(
                                builder.field(builder.use("o"), "new"),
                                "nw",
                                [
                                    (
                                        "field",
                                        library.match(
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "field",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        library.call(
                                                            "field_update_clauses",
                                                            builder.tuple(
                                                                library.a(0),
                                                                builder.use("nw"),
                                                                builder.use("od"),
                                                                library.a(2),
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
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "index",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        library.call(
                                                            "index_update_clauses",
                                                            builder.tuple(builder.use("nw"), builder.use("od")),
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
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "constraint",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        library.call(
                                                            "constraint_update_clauses",
                                                            builder.tuple(
                                                                library.a(0),
                                                                builder.use("nw"),
                                                                builder.use("od"),
                                                                library.a(2),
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
        return library.m(context_field("errs"), "err", builder.tuple(library.new_list("str"), message))

    library.func(
        "node_apply",
        ("tup", "migrate_context", ("list", "op")),
        None,
        lambda: [
            library.if_(
                library.eq(library.len_(library.a(1)), library.int_(1)),
                builder.match_of(
                    library.get(library.a(1), library.int_(0)),
                    "op0",
                    None,
                    (
                        "create",
                        builder.match_of(
                            builder.use("op0"),
                            "n0",
                            builder.sequence(),
                            (
                                "table",
                                builder.sequence(
                                    library.call("table_create", builder.tuple(library.a(0), builder.use("n0"))),
                                    library.ret0(),
                                ),
                            ),
                        ),
                    ),
                    (
                        "delete",
                        builder.match_of(
                            builder.use("op0"),
                            "n0",
                            builder.sequence(),
                            (
                                "table",
                                builder.sequence(
                                    library.call("table_delete", builder.tuple(library.a(0), builder.use("n0"))),
                                    library.ret0(),
                                ),
                            ),
                        ),
                    ),
                    (
                        "update",
                        builder.match_of(
                            builder.field(builder.use("op0"), "new"),
                            "n0",
                            builder.sequence(),
                            (
                                "table",
                                builder.match_of(
                                    builder.field(builder.use("op0"), "old"),
                                    "o0",
                                    builder.sequence(),
                                    (
                                        "table",
                                        builder.sequence(
                                            library.call(
                                                "table_update",
                                                builder.tuple(library.a(0), builder.use("n0"), builder.use("o0")),
                                            ),
                                            library.ret0(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("merged", library.lt(library.int_(1), library.len_(library.a(1)))),
            builder.let("renamed_from", library.new_list("str")),
            builder.let("renames", library.new_list(("tup", "str", "str"))),
            library.each(
                library.a(1),
                "op",
                builder.match_of(
                    builder.use("op"),
                    "u",
                    builder.sequence(),
                    (
                        "update",
                        builder.match_of(
                            library.call(
                                "rename_pair",
                                builder.tuple(
                                    builder.field(builder.use("u"), "new"), builder.field(builder.use("u"), "old")
                                ),
                            ),
                            "pr",
                            builder.sequence(),
                            (
                                "some",
                                library.if_(
                                    library.not_(
                                        library.eq(
                                            library.tuple_element(builder.use("pr"), 0),
                                            library.tuple_element(builder.use("pr"), 1),
                                        )
                                    ),
                                    library.push(
                                        builder.use("renamed_from"), library.tuple_element(builder.use("pr"), 0)
                                    ),
                                    library.push(builder.use("renames"), builder.use("pr")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            library.cell("swap", library.false()),
            library.each(
                builder.use("renames"),
                "rn",
                library.if_(
                    contains(
                        library,
                        builder.use("renamed_from"),
                        lambda element: element,
                        library.tuple_element(builder.use("rn"), 1),
                    ),
                    library.cset("swap", library.true()),
                ),
            ),
            library.if_(
                library.and_(builder.use("merged"), library.cv("swap")),
                builder.let("parts", library.new_list("str")),
                library.each(
                    builder.use("renames"),
                    "rn",
                    library.push(
                        builder.use("parts"),
                        library.cat(
                            library.tuple_element(builder.use("rn"), 0),
                            " to ",
                            library.tuple_element(builder.use("rn"), 1),
                        ),
                    ),
                ),
                error(
                    library.cat(
                        "These renames swap names, which can't be done safely in one migration step; rename through a"
                        " temporary name in an intermediate version instead: ",
                        library.join(builder.use("parts"), ", "),
                    )
                ),
                library.ret0(),
            ),
            library.cell("table_id", library.none("str")),
            builder.let("statements", library.new_list(("list", "str"))),
            library.each(
                library.a(1),
                "op",
                builder.let(
                    "oc",
                    library.call("op_clauses", builder.tuple(library.a(0), builder.use("op"), builder.use("merged"))),
                ),
                builder.let("otid", library.tuple_element(builder.use("oc"), 0)),
                library.if_(
                    library.or_(
                        library.eq(builder.use("otid"), library.s("")),
                        library.match(
                            library.cv("table_id"),
                            "ct",
                            [
                                ("some", library.not_(library.eq(builder.use("ct"), builder.use("otid")))),
                                ("none", library.false()),
                            ],
                        ),
                    ),
                    builder.let("parts", library.new_list("str")),
                    library.each(
                        library.a(1),
                        "dop",
                        library.push(
                            builder.use("parts"),
                            library.match(
                                builder.use("dop"),
                                "o",
                                [
                                    ("create", library.cat("create ", describe(builder.use("o")))),
                                    ("delete", library.cat("delete ", describe(builder.use("o")))),
                                    (
                                        "update",
                                        library.cat("update ", describe(builder.field(builder.use("o"), "new"))),
                                    ),
                                ],
                            ),
                        ),
                    ),
                    error(
                        library.cat(
                            "These schema changes depend on each other and MariaDB can only make them together within"
                            " one table, split them across versions: ",
                            library.join(builder.use("parts"), ", "),
                        )
                    ),
                    library.ret0(),
                ),
                library.if_(
                    library.is_tag(library.cv("table_id"), ["none"]),
                    library.cset("table_id", library.some("str", builder.use("otid"))),
                ),
                library.each(
                    library.tuple_element(builder.use("oc"), 1),
                    "cl",
                    library.push(builder.use("statements"), builder.use("cl")),
                ),
            ),
            library.if_(library.is_tag(library.cv("table_id"), ["none"]), library.ret0()),
            builder.let("t_id", library.unwrap(library.cv("table_id"), "table id missing")),
            library.cell("groups", builder.use("statements")),
            library.if_(
                builder.use("merged"),
                builder.let("flat", library.new_list("str")),
                library.each(
                    builder.use("statements"),
                    "cl",
                    library.each(
                        builder.use("cl"),
                        "c",
                        library.if_(
                            library.not_(
                                contains(library, builder.use("flat"), lambda element: element, builder.use("c"))
                            ),
                            library.push(builder.use("flat"), builder.use("c")),
                        ),
                    ),
                ),
                library.cset("groups", library.new_list(("list", "str"), builder.use("flat"))),
            ),
            library.each(
                library.cv("groups"),
                "cl",
                builder.let("t", new_tokens()),
                tokens_push(builder.use("t"), "alter table"),
                tokens_push_identifier(builder.use("t"), builder.use("t_id")),
                library.cell("first", library.true()),
                library.each(
                    builder.use("cl"),
                    "c",
                    library.if_(library.not_(library.cv("first")), tokens_push(builder.use("t"), ",")),
                    library.cset("first", library.false()),
                    tokens_push(builder.use("t"), builder.use("c")),
                ),
                library.push(context_field("statements"), library.m(builder.use("t"), "text")),
            ),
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
                                            library.call(
                                                "pairs_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "fields"),
                                                    builder.field(builder.use("y"), "fields"),
                                                ),
                                            ),
                                            library.call(
                                                "foreign_key_action_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "on_delete"),
                                                    builder.field(builder.use("y"), "on_delete"),
                                                ),
                                            ),
                                            library.call(
                                                "foreign_key_action_equal",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "on_update"),
                                                    builder.field(builder.use("y"), "on_update"),
                                                ),
                                            ),
                                            library.eq(
                                                builder.field(builder.use("x"), "remote_table"),
                                                builder.field(builder.use("y"), "remote_table"),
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
        return builder.call_method(library.a(2), "has", key)

    def compare(tag):
        return library.variant("comparison", tag)

    def same_kind(kind, body):
        return library.match(library.a(1), "o", [(kind, body)], library.panic("compare across node kinds"))

    new_node, old_node = builder.use("n"), builder.use("o")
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
                                            library.g(library.g(old_node, "def"), "id"),
                                            library.g(library.g(new_node, "def"), "id"),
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
                                library.cond(
                                    created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                    compare("recreate"),
                                    library.cond(
                                        library.or_(
                                            library.not_(library.eq(def_id(new_node), def_id(old_node))),
                                            library.not_(
                                                library.eq(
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
                                library.cond(
                                    library.or_(
                                        created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                        library.not_(
                                            library.eq(
                                                library.g(builder.field(new_node, "def"), "unique"),
                                                library.g(builder.field(old_node, "def"), "unique"),
                                            )
                                        ),
                                        library.not_(
                                            strings_equal(
                                                builder.field(new_node, "fields_old_ids"),
                                                library.g(builder.field(old_node, "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    compare("recreate"),
                                    library.cond(
                                        library.not_(library.eq(def_id(new_node), def_id(old_node))),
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
                                library.cond(
                                    library.or_(
                                        created(graph_id(library, GRAPH_ID_TABLE, builder.field(new_node, "table_id"))),
                                        library.not_(
                                            library.call(
                                                "constraint_type_equal",
                                                builder.tuple(
                                                    builder.field(new_node, "type_old_ids"),
                                                    library.g(builder.field(old_node, "def"), "type"),
                                                ),
                                            )
                                        ),
                                        library.block_value(
                                            library.cell("any_created", library.false()),
                                            library.each(
                                                builder.field(new_node, "remote_keys"),
                                                "rk",
                                                library.if_(
                                                    created(builder.use("rk")),
                                                    library.cset("any_created", library.true()),
                                                ),
                                            ),
                                            library.cv("any_created"),
                                        ),
                                        library.and_(
                                            library.is_tag(
                                                library.g(builder.field(new_node, "def"), "type"), ["foreign_key"]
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
                                    library.cond(
                                        library.not_(library.eq(def_id(new_node), def_id(old_node))),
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
        return library.eq(builder.field(node, "table_id"), library.g(builder.use("root"), "table_id"))

    def coalesce(create):
        node = builder.use("x")
        absorbed_constraint = library.and_(
            same_table(node),
            library.match(
                library.g(builder.field(node, "def"), "type"),
                "cty",
                [
                    ("primary_key", library.true()),
                    (
                        "foreign_key",
                        library.eq(
                            builder.field(builder.use("cty"), "remote_table"),
                            library.g(builder.use("root"), "table_id"),
                        ),
                    ),
                ],
            ),
        )

        def absorb(condition, extra):
            return library.cond(
                condition, library.block_value(*extra, library.none("node")), library.some("node", library.a(1))
            )

        cases = [
            ("field", absorb(same_table(node), [])),
            (
                "constraint",
                absorb(
                    absorbed_constraint,
                    [library.m(builder.use("root"), "put_constraint", builder.field(node, "def"))] if create else [],
                ),
            ),
            (
                "index",
                absorb(
                    same_table(node),
                    [library.m(builder.use("root"), "put_index", builder.field(node, "def"))] if create else [],
                ),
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
        # the crate's `names` scope: the current table id for the old names, the old one for the new names
        return library.cond(
            library.a(1),
            builder.field(node, "table_id"),
            library.option_or(builder.field(node, "table_renamed_from"), "trf", builder.field(node, "table_id")),
        )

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
                                "str", library.cat("t", SEPARATOR, library.g(library.g(new_node, "def"), "id"))
                            ),
                        ),
                        (
                            "field",
                            library.new_list(
                                "str", library.cat("c", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node))
                            ),
                        ),
                        (
                            "constraint",
                            library.match(
                                library.g(builder.field(new_node, "def"), "type"),
                                "_",
                                [
                                    (
                                        "primary_key",
                                        library.new_list(
                                            "str", library.cat("i", SEPARATOR, scope(new_node), SEPARATOR, "PRIMARY")
                                        ),
                                    ),
                                    (
                                        "foreign_key",
                                        library.new_list(
                                            "str",
                                            library.cat("f", SEPARATOR, def_id(new_node)),
                                            library.cat("i", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node)),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        (
                            "index",
                            library.new_list(
                                "str", library.cat("i", SEPARATOR, scope(new_node), SEPARATOR, def_id(new_node))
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
                                library.g(library.g(new_node, "def"), "renamed_from"),
                                "rf",
                                [
                                    ("some", library.some("str", graph_id(library, GRAPH_ID_TABLE, builder.use("rf")))),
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
        return library.cond(
            library.lt(library.int_(0), library.len_(list_)),
            library.some(PAIR, builder.tuple(table, library.get(list_, library.int_(0)))),
            library.none(PAIR),
        )

    def old_table(node):
        return library.option_or(builder.field(node, "table_renamed_from"), "ltrf", builder.field(node, "table_id"))

    library.func(
        "leading_column_new",
        "node",
        ("opt", PAIR),
        lambda: [
            library.ret(
                library.match(
                    builder.use("arg"),
                    "x",
                    [
                        (
                            "index",
                            first_with(builder.field(builder.use("x"), "fields_old_ids"), old_table(builder.use("x"))),
                        ),
                        (
                            "constraint",
                            library.match(
                                builder.field(builder.use("x"), "type_old_ids"),
                                "pk",
                                [
                                    (
                                        "primary_key",
                                        first_with(
                                            builder.field(builder.use("pk"), "fields"), old_table(builder.use("x"))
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
    library.obj(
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
    library.func(
        "column_entry",
        ("tup", ("list", "ordered_column"), "str", "str"),
        "ordered_column",
        lambda: [
            builder.let("k", library.cat(library.a(1), SEPARATOR, library.a(2))),
            builder.match_of(
                find(
                    library, library.a(0), lambda column: library.g(column, "key"), builder.use("k"), "ordered_column"
                ),
                "c",
                builder.sequence(),
                ("some", library.ret(builder.use("c"))),
            ),
            builder.let(
                "c",
                library.new(
                    "ordered_column",
                    entry("key", builder.use("k")),
                    entry("kept_key", library.false()),
                    entry("needed_before", library.false()),
                    entry("add_keys", library.new_list("int")),
                    entry("remove_keys", library.new_list("int")),
                    entry("add_need", library.new_list("int")),
                    entry("remove_need", library.new_list("int")),
                ),
            ),
            sorted_put(library, library.a(0), builder.use("c"), lambda column: library.g(column, "key")),
            library.ret(builder.use("c")),
        ],
    )

    def column_entry(table, column):
        return library.call("column_entry", builder.tuple(builder.use("cols"), table, column))

    def field_old_column(node):
        return old_table(node), library.option_or(
            library.g(builder.field(node, "def"), "renamed_from"), "frf", def_id(node)
        )

    def auto(node):
        return builder.field(library.g(builder.field(node, "def"), "type"), "auto_increment")

    library.func(
        "node_ordering",
        ("tup", ("list", ("tup", "node", "int")), ("list", "op")),
        ("list", ("tup", "int", "int")),
        lambda: [
            builder.let("cols", library.new_list("ordered_column")),
            library.each(
                library.a(0),
                "nw",
                builder.let("nn", library.tuple_element(builder.use("nw"), 0)),
                builder.let("ni", library.tuple_element(builder.use("nw"), 1)),
                builder.match_of(
                    library.call("leading_column_new", builder.use("nn")),
                    "lc",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.or_(
                                library.eq(builder.use("ni"), library.int_(-1)),
                                library.is_tag(library.get(library.a(1), builder.use("ni")), ["update"]),
                            ),
                            library.m(
                                column_entry(
                                    library.tuple_element(builder.use("lc"), 0),
                                    library.tuple_element(builder.use("lc"), 1),
                                ),
                                "set_kept",
                            ),
                        ),
                    ),
                ),
                library.if_(
                    library.eq(builder.use("ni"), library.int_(-1)),
                    builder.match_of(
                        builder.use("nn"),
                        "x",
                        builder.sequence(),
                        (
                            "field",
                            library.m(
                                column_entry(*field_old_column(builder.use("x"))), "or_needed", auto(builder.use("x"))
                            ),
                        ),
                    ),
                ),
            ),
            library.range_(
                library.len_(library.a(1)),
                "i",
                builder.match_of(
                    library.get(library.a(1), builder.use("i")),
                    "op",
                    None,
                    (
                        "create",
                        builder.match_of(
                            builder.use("op"),
                            "x",
                            builder.match_of(
                                library.call("leading_column_new", builder.use("op")),
                                "lc",
                                builder.sequence(),
                                (
                                    "some",
                                    library.push(
                                        library.g(
                                            column_entry(
                                                library.tuple_element(builder.use("lc"), 0),
                                                library.tuple_element(builder.use("lc"), 1),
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
                                    auto(builder.use("x")),
                                    library.push(
                                        library.g(column_entry(*field_old_column(builder.use("x"))), "add_need"),
                                        builder.use("i"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    (
                        "delete",
                        builder.match_of(
                            builder.use("op"),
                            "x",
                            builder.sequence(),
                            (
                                "field",
                                library.if_(
                                    auto(builder.use("x")),
                                    builder.let(
                                        "dc",
                                        column_entry(
                                            builder.field(builder.use("x"), "table_id"), def_id(builder.use("x"))
                                        ),
                                    ),
                                    library.m(builder.use("dc"), "or_needed", library.true()),
                                    library.push(library.g(builder.use("dc"), "remove_need"), builder.use("i")),
                                ),
                            ),
                            (
                                "index",
                                library.if_(
                                    library.lt(
                                        library.int_(0),
                                        library.len_(library.g(builder.field(builder.use("x"), "def"), "fields")),
                                    ),
                                    library.push(
                                        library.g(
                                            column_entry(
                                                builder.field(builder.use("x"), "table_id"),
                                                library.get(
                                                    library.g(builder.field(builder.use("x"), "def"), "fields"),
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
                                    library.g(builder.field(builder.use("x"), "def"), "type"),
                                    "pk",
                                    builder.sequence(),
                                    (
                                        "primary_key",
                                        library.if_(
                                            library.lt(
                                                library.int_(0),
                                                library.len_(builder.field(builder.use("pk"), "fields")),
                                            ),
                                            library.push(
                                                library.g(
                                                    column_entry(
                                                        builder.field(builder.use("x"), "table_id"),
                                                        library.get(
                                                            builder.field(builder.use("pk"), "fields"), library.int_(0)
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
                            builder.field(builder.use("op"), "new"),
                            "nf",
                            builder.sequence(),
                            (
                                "field",
                                builder.match_of(
                                    builder.field(builder.use("op"), "old"),
                                    "of",
                                    builder.sequence(),
                                    (
                                        "field",
                                        builder.sequence(
                                            builder.let(
                                                "uc",
                                                column_entry(
                                                    builder.field(builder.use("of"), "table_id"),
                                                    def_id(builder.use("of")),
                                                ),
                                            ),
                                            library.m(builder.use("uc"), "or_needed", auto(builder.use("of"))),
                                            library.if_(
                                                library.and_(
                                                    auto(builder.use("of")), library.not_(auto(builder.use("nf")))
                                                ),
                                                library.push(
                                                    library.g(builder.use("uc"), "remove_need"), builder.use("i")
                                                ),
                                            ),
                                            library.if_(
                                                library.and_(
                                                    library.not_(auto(builder.use("of"))), auto(builder.use("nf"))
                                                ),
                                                library.push(
                                                    library.g(builder.use("uc"), "add_need"), builder.use("i")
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
                builder.use("cols"),
                "c",
                builder.module_builder.labeled(
                    "oc",
                    builder.sequence(
                        library.if_(library.g(builder.use("c"), "kept_key"), builder.module_builder.return_label("oc")),
                        library.if_(
                            library.g(builder.use("c"), "needed_before"),
                            library.each(
                                library.g(builder.use("c"), "remove_keys"),
                                "rm",
                                library.each(
                                    library.g(builder.use("c"), "add_keys"),
                                    "ad",
                                    library.push(
                                        builder.use("out"), builder.tuple(builder.use("ad"), builder.use("rm"))
                                    ),
                                ),
                                library.each(
                                    library.g(builder.use("c"), "remove_need"),
                                    "ad",
                                    library.push(
                                        builder.use("out"), builder.tuple(builder.use("ad"), builder.use("rm"))
                                    ),
                                ),
                            ),
                        ),
                        library.each(
                            library.g(builder.use("c"), "add_need"),
                            "nd",
                            library.each(
                                library.g(builder.use("c"), "add_keys"),
                                "ad",
                                library.push(builder.use("out"), builder.tuple(builder.use("ad"), builder.use("nd"))),
                            ),
                        ),
                    ),
                ),
            ),
            library.ret(builder.use("out")),
        ],
    )

    # ---- the per-version checks of `generate`

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    def unsigned_to_long(value):
        return module_builder.as_(value, module_builder.types_long())

    def version_error(*parts):
        return library.m(library.a(0), "err", builder.tuple(builder.use("tpath"), library.cat(*parts)))

    def prim_of(field):
        return builder.field(library.g(field, "type"), "type", "type", "type")

    library.func(
        "field_unbounded",
        "field",
        "bool",
        lambda: [
            builder.let("ft", library.g(builder.use("arg"), "type")),
            library.ret(
                library.match(
                    builder.field(builder.use("ft"), "variant"),
                    "v",
                    [
                        (
                            "some",
                            library.is_tag(
                                builder.use("v"),
                                ["tiny_text", "text", "medium_text", "tiny_blob", "blob", "medium_blob"],
                            ),
                        ),
                        (
                            "none",
                            library.and_(
                                library.is_tag(
                                    builder.field(builder.use("ft"), "type", "type", "type"), ["string", "bytes"]
                                ),
                                library.is_tag(builder.field(builder.use("ft"), "max_len"), ["none"]),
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
    library.func(
        "key_fields",
        ("tup", "errs", ("list", "str"), "table", ("list", "str"), "str"),
        None,
        lambda: [
            library.each(
                library.a(3),
                "f",
                builder.match_of(
                    find(
                        library,
                        library.g(library.a(2), "fields"),
                        lambda element: library.g(element, "id"),
                        builder.use("f"),
                        "field",
                    ),
                    "fl",
                    builder.sequence(),
                    (
                        "some",
                        library.if_(
                            library.call("field_unbounded", builder.use("fl")),
                            library.m(
                                library.a(0),
                                "err",
                                builder.tuple(
                                    library.a(1),
                                    library.cat("Field ", builder.use("f"), " is used in ", library.a(4), KEY_MESSAGE),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )

    def field_checks():
        field = builder.use("f")
        field_type = library.g(field, "type")
        field_id = library.g(field, "id")
        base = prim_of(field)
        return [
            builder.let(
                "is_time", library.is_tag(base, [tag for tag, kind in TEMPORAL.items() if kind in ("datetime", "time")])
            ),
            builder.let("is_decimal", library.is_tag(base, ["decimal"])),
            builder.match_of(
                builder.field(field_type, "precision"),
                "pr0",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("pr", byte_to_int(builder.use("pr0"))),
                        library.ifel(
                            library.and_(builder.use("is_time"), library.lt(library.int_(6), builder.use("pr"))),
                            [
                                version_error(
                                    "Field ",
                                    field_id,
                                    " has precision ",
                                    library.to_s(builder.use("pr")),
                                    ", but MariaDB's maximum for datetimes and times is 6",
                                )
                            ],
                            [
                                library.ifel(
                                    library.and_(
                                        builder.use("is_decimal"),
                                        library.or_(
                                            library.lt(builder.use("pr"), library.int_(1)),
                                            library.lt(library.int_(65), builder.use("pr")),
                                        ),
                                    ),
                                    [
                                        version_error(
                                            "Field ",
                                            field_id,
                                            " has precision ",
                                            library.to_s(builder.use("pr")),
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
                "sc0",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("sc", byte_to_int(builder.use("sc0"))),
                        library.ifel(
                            library.not_(builder.use("is_decimal")),
                            [version_error("Field ", field_id, " has a scale but isn't a decimal field")],
                            [
                                builder.match_of(
                                    builder.field(field_type, "precision"),
                                    "pr1",
                                    None,
                                    (
                                        "some",
                                        library.if_(
                                            library.or_(
                                                library.lt(library.int_(38), builder.use("sc")),
                                                library.lt(byte_to_int(builder.use("pr1")), builder.use("sc")),
                                            ),
                                            version_error(
                                                "Field ",
                                                field_id,
                                                " has scale ",
                                                library.to_s(builder.use("sc")),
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
                    "vr",
                    [
                        (
                            "some",
                            library.match(
                                builder.use("vr"),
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
                "vr2",
                None,
                (
                    "some",
                    library.ifel(
                        library.is_tag(builder.use("vr2"), ["char", "binary"]),
                        [
                            builder.match_of(
                                builder.field(field_type, "max_len"),
                                "ml",
                                builder.sequence(),
                                (
                                    "some",
                                    library.if_(
                                        library.lt(library.long(255), unsigned_to_long(builder.use("ml"))),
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
            "key_fields", builder.tuple(library.a(0), builder.use("tpath"), builder.use("t"), fields, what)
        )

    library.func(
        "validate_version",
        ("tup", "errs", ("list", "str"), "version"),
        None,
        lambda: [
            library.each(
                library.g(library.a(2), "tables"),
                "t",
                builder.let(
                    "tpath",
                    library.call(
                        "path_push",
                        builder.tuple(library.a(1), library.cat("Table ", library.g(builder.use("t"), "id"))),
                    ),
                ),
                builder.let("auto_fields", library.new_list("str")),
                library.each(library.g(builder.use("t"), "fields"), "f", *field_checks()),
                library.if_(
                    library.lt(library.int_(1), library.len_(builder.use("auto_fields"))),
                    builder.let("quoted", library.new_list("str")),
                    library.each(
                        builder.use("auto_fields"),
                        "af",
                        library.push(builder.use("quoted"), library.cat('"', builder.use("af"), '"')),
                    ),
                    version_error(
                        "MariaDB only allows one auto increment field per table, but this has [",
                        library.join(builder.use("quoted"), ", "),
                        "]",
                    ),
                ),
                builder.let("keyed_first", library.new_list("str")),
                library.each(
                    library.g(builder.use("t"), "constraints"),
                    "c",
                    builder.match_of(
                        library.g(builder.use("c"), "type"),
                        "ct",
                        None,
                        (
                            "primary_key",
                            builder.sequence(
                                key_fields(
                                    builder.field(builder.use("ct"), "fields"),
                                    library.cat("primary key ", library.g(builder.use("c"), "id")),
                                ),
                                library.if_(
                                    library.lt(
                                        library.int_(0), library.len_(builder.field(builder.use("ct"), "fields"))
                                    ),
                                    library.push(
                                        builder.use("keyed_first"),
                                        library.get(builder.field(builder.use("ct"), "fields"), library.int_(0)),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "foreign_key",
                            builder.sequence(
                                builder.let("locals", library.new_list("str")),
                                library.each(
                                    builder.field(builder.use("ct"), "fields"),
                                    "pr",
                                    library.push(builder.use("locals"), library.tuple_element(builder.use("pr"), 0)),
                                ),
                                key_fields(
                                    builder.use("locals"),
                                    library.cat("foreign key ", library.g(builder.use("c"), "id")),
                                ),
                                library.if_(
                                    library.or_(
                                        is_set_null(builder.field(builder.use("ct"), "on_delete"), "odl"),
                                        is_set_null(builder.field(builder.use("ct"), "on_update"), "oup"),
                                    ),
                                    library.each(
                                        builder.use("locals"),
                                        "l",
                                        builder.match_of(
                                            find(
                                                library,
                                                library.g(builder.use("t"), "fields"),
                                                lambda element: library.g(element, "id"),
                                                builder.use("l"),
                                                "field",
                                            ),
                                            "lf",
                                            builder.sequence(),
                                            (
                                                "some",
                                                library.if_(
                                                    library.not_(
                                                        builder.field(
                                                            library.g(builder.use("lf"), "type"), "type", "opt"
                                                        )
                                                    ),
                                                    version_error(
                                                        "Foreign key ",
                                                        library.g(builder.use("c"), "id"),
                                                        " sets field ",
                                                        builder.use("l"),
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
                                        library.g(library.a(2), "tables"),
                                        lambda element: library.g(element, "id"),
                                        builder.field(builder.use("ct"), "remote_table"),
                                        "table",
                                    ),
                                    "rt",
                                    builder.sequence(),
                                    (
                                        "some",
                                        library.each(
                                            builder.field(builder.use("ct"), "fields"),
                                            "pr",
                                            builder.match_of(
                                                find(
                                                    library,
                                                    library.g(builder.use("rt"), "fields"),
                                                    lambda element: library.g(element, "id"),
                                                    library.tuple_element(builder.use("pr"), 1),
                                                    "field",
                                                ),
                                                "rf",
                                                builder.sequence(),
                                                (
                                                    "some",
                                                    library.if_(
                                                        library.call("field_unbounded", builder.use("rf")),
                                                        version_error(
                                                            "Foreign key ",
                                                            library.g(builder.use("c"), "id"),
                                                            " references field ",
                                                            builder.field(builder.use("ct"), "remote_table"),
                                                            ".",
                                                            library.tuple_element(builder.use("pr"), 1),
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
                    library.g(builder.use("t"), "indices"),
                    "ix",
                    library.if_(
                        library.not_(library.g(builder.use("ix"), "unique")),
                        key_fields(
                            library.g(builder.use("ix"), "fields"),
                            library.cat("index ", library.g(builder.use("ix"), "id")),
                        ),
                    ),
                    library.if_(
                        library.lt(library.int_(0), library.len_(library.g(builder.use("ix"), "fields"))),
                        library.push(
                            builder.use("keyed_first"),
                            library.get(library.g(builder.use("ix"), "fields"), library.int_(0)),
                        ),
                    ),
                ),
                library.each(
                    builder.use("auto_fields"),
                    "af",
                    library.if_(
                        library.not_(
                            contains(library, builder.use("keyed_first"), lambda element: element, builder.use("af"))
                        ),
                        version_error(
                            "MariaDB requires auto increment fields to be the first field in the primary key or an"
                            " index, but ",
                            builder.use("af"),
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
        return library.cset(
            "h",
            module_builder.operator_mul(
                module_builder.operator_xor(library.cv("h"), byte_long), library.long(FNV_PRIME)
            ),
        )

    library.func(
        "statements_hash",
        ("list", "str"),
        "str",
        lambda: [
            # built from halves: a 64-bit literal doesn't survive the module's number encoding
            library.cell(
                "h",
                module_builder.operator_or(
                    module_builder.operator_shl(library.long(FNV_OFFSET_HIGH), library.long(32)),
                    library.long(FNV_OFFSET_LOW),
                ),
            ),
            library.each(
                builder.use("arg"),
                "st",
                library.each(
                    builder.call(module_builder.eval_str_utf8(), builder.use("st")),
                    "b",
                    fnv_step(
                        module_builder.operator_and(
                            module_builder.as_(builder.use("b"), module_builder.types_long()), library.long(255)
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
                    "nib",
                    module_builder.operator_and(
                        module_builder.operator_ushr(
                            library.cv("h"),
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
                        builder.use("hex"), builder.call_method(builder.use("nib"), "wrap", module_builder.types_int())
                    ),
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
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

    library.func(
        "migrate",
        ("list", ("tup", "long", "version")),
        "migration_res",
        lambda: [
            library.if_(
                library.eq(library.len_(builder.use("arg")), library.int_(0)),
                library.ret(err_one(library.s("No versions provided"))),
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
                            err_one(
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
                library.call(
                    "validate_version", builder.tuple(builder.use("errs"), builder.use("path"), builder.use("version"))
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
                builder.let("stmts", library.g(builder.use("state"), "statements")),
                library.push(
                    builder.use("versions"),
                    library.mk(
                        "migration_version",
                        entry("version", builder.use("vi")),
                        entry("statements", builder.use("stmts")),
                        entry("hash", library.call("statements_hash", builder.use("stmts"))),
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
                                    "create table if not exists `__good_version` (`rid` int primary key, `version`"
                                    " bigint not null, `step` bigint not null, `hash` varchar(16) not null)"
                                ),
                                library.s(
                                    "insert into `__good_version` (`rid`, `version`, `step`, `hash`) values (0, -1, 0,"
                                    " '') on duplicate key update `rid` = `rid`"
                                ),
                            ),
                        ),
                        entry("lock", library.s("select get_lock(concat('good_ormning_', md5(database())), 31536000)")),
                        entry("unlock", library.s("select release_lock(concat('good_ormning_', md5(database())))")),
                        entry(
                            "get_version",
                            library.s("select `version`, `step`, `hash` from `__good_version` where `rid` = 0"),
                        ),
                        entry(
                            "get_schema_version", library.s("select `version` from `__good_version` where `rid` = 0")
                        ),
                        entry(
                            "set_step", library.s("update `__good_version` set `step` = ?, `hash` = ? where `rid` = 0")
                        ),
                        entry(
                            "set_version",
                            library.s(
                                "update `__good_version` set `version` = ?, `step` = 0, `hash` = '' where `rid` = 0"
                            ),
                        ),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
