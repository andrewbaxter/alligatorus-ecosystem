"""good-ormning-pg.atz, migration part: the node operations of `pg/graph/*.rs` and `migrate`, the migration half of
the crate's `generate` (good-ormning's `pg/mod.rs`)."""

from ..eco_mb import entry
from . import migrate_common
from .common import find
from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_FIELD, GRAPH_ID_INDEX, GRAPH_ID_TABLE, SEPARATOR, graph_id


def declare(library):
    builder = library.builder

    def tok():
        return library.call("tokens_new")

    def field_of(table, key):
        return library.unwrap(
            find(library, library.g(table, "fields"), lambda f: library.g(f, "key"), key, "field"), "field missing"
        )

    def table_of(version, key):
        return library.unwrap(
            find(library, library.g(version, "tables"), lambda t: library.g(t, "id"), key, "table"), "table missing"
        )

    def ctx(field):
        return library.g(library.a(0), field)

    def push_stmt(t):
        return library.push(ctx("statements"), library.m(t, "text"))

    def ts(t, x):
        return library.m(t, "s", library.s(x) if isinstance(x, str) else x)

    def tid(t, x):
        return library.m(t, "id", x)

    def constraint_body(t, ctype, local_of, remote_of):
        """`primary key ( .. )` / `foreign key ( .. ) references "remote" ( .. )` into the tokens `t`; `local_of(key)`
        the SQL name of a field of the constraint's table, `remote_of(remote_table, key)` of the remote one."""
        return builder.match_of(
            ctype,
            "ct",
            None,
            (
                "primary_key",
                builder.sequence(
                    ts(t, "primary key ("),
                    migrate_common.comma_identifiers(
                        library, t, builder.field(builder.use("ct"), "fields"), "pf", local_of
                    ),
                    ts(t, ")"),
                ),
            ),
            (
                "foreign_key",
                builder.sequence(
                    ts(t, "foreign key ("),
                    migrate_common.comma_identifiers(
                        library,
                        t,
                        builder.field(builder.use("ct"), "fields"),
                        "lf",
                        lambda pr: local_of(library.tuple_element(pr, 0)),
                    ),
                    ts(t, ") references"),
                    tid(
                        t,
                        builder.call_method(
                            ctx("table_sql_names"), "get", builder.field(builder.use("ct"), "remote_table")
                        ),
                    ),
                    ts(t, "("),
                    builder.let("remote", table_of(ctx("version"), builder.field(builder.use("ct"), "remote_table"))),
                    migrate_common.comma_identifiers(
                        library,
                        t,
                        builder.field(builder.use("ct"), "fields"),
                        "rf",
                        lambda pr: remote_of(builder.use("remote"), library.tuple_element(pr, 1)),
                    ),
                    ts(t, ")"),
                ),
            ),
        )

    def remote_elsewhere(ctype, table_id):
        """Whether the constraint type is a foreign key to a table other than `table_id`."""
        return library.match(
            ctype,
            "rx",
            [("foreign_key", library.not_(library.eq(builder.field(builder.use("rx"), "remote_table"), table_id)))],
            library.false(),
        )

    # ---- table

    def table_create():
        n = library.a(1)
        d = library.g(n, "def")
        return [
            builder.let("t", tok()),
            ts(builder.use("t"), "create table"),
            tid(builder.use("t"), library.g(d, "id")),
            ts(builder.use("t"), "("),
            library.cell("first", library.true()),
            library.each(
                library.g(d, "fields"),
                "f",
                library.if_(library.not_(library.cv("first")), ts(builder.use("t"), ",")),
                library.cset("first", library.false()),
                tid(builder.use("t"), library.g(builder.use("f"), "id")),
                ts(
                    builder.use("t"),
                    library.call(
                        "to_sql_type", builder.field(library.g(builder.use("f"), "type"), "type", "type", "type")
                    ),
                ),
                library.if_(
                    library.not_(builder.field(library.g(builder.use("f"), "type"), "type", "opt")),
                    ts(builder.use("t"), "not null"),
                ),
            ),
            library.each(
                library.g(n, "constraints"),
                "c",
                # Foreign keys to other tables are added separately, after the remote table is created
                library.if_(
                    library.not_(remote_elsewhere(library.g(builder.use("c"), "type"), library.g(n, "table_id"))),
                    library.if_(library.not_(library.cv("first")), ts(builder.use("t"), ",")),
                    library.cset("first", library.false()),
                    ts(builder.use("t"), "constraint"),
                    tid(builder.use("t"), library.g(builder.use("c"), "id")),
                    constraint_body(
                        builder.use("t"),
                        library.g(builder.use("c"), "type"),
                        lambda k: library.g(field_of(d, k), "id"),
                        lambda rt, k: library.g(field_of(rt, k), "id"),
                    ),
                ),
            ),
            ts(builder.use("t"), ")"),
            push_stmt(builder.use("t")),
            library.each(
                library.g(n, "indices"),
                "ix",
                builder.let("it", tok()),
                ts(builder.use("it"), "create"),
                library.if_(library.g(builder.use("ix"), "unique"), ts(builder.use("it"), "unique")),
                ts(builder.use("it"), "index"),
                tid(builder.use("it"), library.g(builder.use("ix"), "id")),
                ts(builder.use("it"), "on"),
                tid(builder.use("it"), library.g(d, "id")),
                ts(builder.use("it"), "("),
                migrate_common.comma_identifiers(
                    library,
                    builder.use("it"),
                    library.g(builder.use("ix"), "fields"),
                    "xf",
                    lambda k: library.g(field_of(d, k), "id"),
                ),
                ts(builder.use("it"), ")"),
                push_stmt(builder.use("it")),
            ),
        ]

    library.func("table_create", ("tup", "migrate_ctx", "node_table"), None, table_create)

    # ---- field

    def field_create():
        n = library.a(1)
        d = builder.field(n, "def")
        ft = library.g(d, "type")
        return [
            builder.let(
                "path", library.new_list("str", library.cat(builder.field(n, "table_id"), ".", library.g(d, "id")))
            ),
            library.if_(
                library.is_tag(builder.field(ft, "type", "type", "type"), ["auto"]),
                library.m(
                    ctx("errs"),
                    "err",
                    builder.tuple(
                        builder.use("path"), library.s("Auto (serial) fields can't be added after table creation")
                    ),
                ),
            ),
            builder.let("t", tok()),
            ts(builder.use("t"), "alter table"),
            tid(builder.use("t"), builder.field(n, "table_id")),
            ts(builder.use("t"), "add column"),
            tid(builder.use("t"), library.g(d, "id")),
            ts(builder.use("t"), library.call("to_sql_type", builder.field(ft, "type", "type", "type"))),
            library.if_(
                library.not_(builder.field(ft, "type", "opt")),
                builder.match_of(
                    builder.field(ft, "migration_default"),
                    "dflt",
                    None,
                    (
                        "some",
                        builder.sequence(
                            ts(builder.use("t"), "not null default"),
                            ts(
                                builder.use("t"),
                                library.call(
                                    "migration_default_sql",
                                    builder.tuple(
                                        library.a(0),
                                        builder.use("path"),
                                        builder.field(n, "table_id"),
                                        d,
                                        builder.use("dflt"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    (
                        "none",
                        library.m(
                            ctx("errs"),
                            "err",
                            builder.tuple(builder.use("path"), library.s("New column missing default")),
                        ),
                    ),
                ),
            ),
            push_stmt(builder.use("t")),
            library.if_(
                library.and_(
                    library.not_(builder.field(ft, "type", "opt")),
                    library.is_some(builder.field(ft, "migration_default")),
                ),
                migrate_common.statement(
                    library,
                    push_stmt,
                    "alter table",
                    ("id", builder.field(n, "table_id")),
                    "alter column",
                    ("id", library.g(d, "id")),
                    "drop default",
                ),
            ),
        ]

    library.func("field_create", ("tup", "migrate_ctx", "node_field"), None, field_create)

    def field_update():
        n, o = library.a(1), library.a(2)
        tbl = builder.field(n, "table_id")
        fid = library.g(builder.field(n, "def"), "id")
        t = builder.field(library.g(builder.field(n, "def"), "type"), "type")
        ot = builder.field(library.g(builder.field(o, "def"), "type"), "type")
        return [
            library.if_(
                library.not_(library.eq(fid, library.g(builder.field(o, "def"), "id"))),
                migrate_common.statement(
                    library,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "rename column",
                    ("id", library.g(builder.field(o, "def"), "id")),
                    "to",
                    ("id", fid),
                ),
            ),
            library.ifel(
                library.and_(builder.field(t, "opt"), library.not_(builder.field(ot, "opt"))),
                [
                    migrate_common.statement(
                        library, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "drop not null"
                    )
                ],
                [
                    library.if_(
                        library.and_(library.not_(builder.field(t, "opt")), builder.field(ot, "opt")),
                        migrate_common.statement(
                            library, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "set not null"
                        ),
                    )
                ],
            ),
            library.if_(
                library.not_(
                    library.call(
                        "prim_eq", builder.tuple(builder.field(t, "type", "type"), builder.field(ot, "type", "type"))
                    )
                ),
                migrate_common.statement(
                    library,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "alter column",
                    ("id", fid),
                    "set type",
                    ("s", library.call("to_sql_type", builder.field(t, "type", "type"))),
                ),
            ),
        ]

    library.func("field_update", ("tup", "migrate_ctx", "node_field", "node_field"), None, field_update)

    # ---- index

    library.func(
        "index_create",
        ("tup", "migrate_ctx", "node_index"),
        None,
        lambda: [
            builder.let("d", builder.field(library.a(1), "def")),
            builder.let("t", tok()),
            ts(builder.use("t"), "create"),
            library.if_(library.g(builder.use("d"), "unique"), ts(builder.use("t"), "unique")),
            ts(builder.use("t"), "index"),
            tid(builder.use("t"), library.g(builder.use("d"), "id")),
            ts(builder.use("t"), "on"),
            tid(builder.use("t"), builder.field(library.a(1), "table_id")),
            ts(builder.use("t"), "("),
            builder.let("tbl", table_of(ctx("version"), builder.field(library.a(1), "table_id"))),
            migrate_common.comma_identifiers(
                library,
                builder.use("t"),
                library.g(builder.use("d"), "fields"),
                "xf",
                lambda k: library.g(field_of(builder.use("tbl"), k), "id"),
            ),
            ts(builder.use("t"), ")"),
            push_stmt(builder.use("t")),
        ],
    )

    # ---- constraint

    library.func(
        "constraint_create",
        ("tup", "migrate_ctx", "node_constraint"),
        None,
        lambda: [
            builder.let("tbl", table_of(ctx("version"), builder.field(library.a(1), "table_id"))),
            builder.let("t", tok()),
            ts(builder.use("t"), "alter table"),
            tid(builder.use("t"), builder.field(library.a(1), "table_id")),
            ts(builder.use("t"), "add constraint"),
            tid(builder.use("t"), library.g(builder.field(library.a(1), "def"), "id")),
            constraint_body(
                builder.use("t"),
                library.g(builder.field(library.a(1), "def"), "type"),
                lambda k: library.g(field_of(builder.use("tbl"), k), "id"),
                lambda rt, k: library.g(field_of(rt, k), "id"),
            ),
            push_stmt(builder.use("t")),
        ],
    )

    # ---- dispatch

    library.func(
        "node_create",
        ("tup", "migrate_ctx", "node"),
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

    def nid(x):
        return library.g(builder.field(x, "def"), "id")

    library.func(
        "node_delete",
        ("tup", "migrate_ctx", "node"),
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
                            push_stmt,
                            "drop table",
                            ("id", library.g(library.g(builder.use("n"), "def"), "id")),
                        ),
                    ),
                    (
                        "field",
                        migrate_common.statement(
                            library,
                            push_stmt,
                            "alter table",
                            ("id", builder.field(builder.use("n"), "table_id")),
                            "drop column",
                            ("id", nid(builder.use("n"))),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.statement(library, push_stmt, "drop index", ("id", nid(builder.use("n")))),
                    ),
                    (
                        "constraint",
                        migrate_common.statement(
                            library,
                            push_stmt,
                            "alter table",
                            ("id", builder.field(builder.use("n"), "table_id")),
                            "drop constraint",
                            ("id", nid(builder.use("n"))),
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
        ("tup", "migrate_ctx", "node", "node"),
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
                                push_stmt,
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
                            library.not_(library.eq(nid(builder.use("n")), nid(builder.use("o")))),
                            migrate_common.statement(
                                library,
                                push_stmt,
                                "alter index",
                                ("id", nid(builder.use("o"))),
                                "rename to",
                                ("id", nid(builder.use("n"))),
                            ),
                        ),
                    ),
                    update_case(
                        "constraint",
                        library.if_(
                            library.not_(library.eq(nid(builder.use("n")), nid(builder.use("o")))),
                            migrate_common.statement(
                                library,
                                push_stmt,
                                "alter table",
                                ("id", builder.field(builder.use("n"), "table_id")),
                                "rename constraint",
                                ("id", nid(builder.use("o"))),
                                "to",
                                ("id", nid(builder.use("n"))),
                            ),
                        ),
                    ),
                ],
            )
        ],
    )

    library.func(
        "node_apply",
        ("tup", "migrate_ctx", ("list", "op")),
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
                        ctx("errs"),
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

    def strs_eq(a, b):
        return library.call("strs_eq", builder.tuple(a, b))

    library.func(
        "strs_eq",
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
        "pairs_eq",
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
        "ctype_eq",
        ("tup", "ctype", "ctype"),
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
                                        strs_eq(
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
                                                "pairs_eq",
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

    def cmp(tag):
        return library.variant("cmp", tag)

    def same_kind(kind, body):
        return library.match(library.a(1), "o", [(kind, body)], library.panic("compare across node kinds"))

    def changed(a, b):
        return library.not_(library.eq(a, b))

    library.func(
        "node_compare",
        ("tup", "node", "node", ("map", "str", "int_box")),
        "cmp",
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
                                    cmp("update"),
                                    cmp("do_nothing"),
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
                                        cmp("recreate"),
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
                                                        "prim_eq",
                                                        builder.tuple(
                                                            builder.field(builder.use("t"), "type", "type"),
                                                            builder.field(builder.use("ot"), "type", "type"),
                                                        ),
                                                    )
                                                ),
                                            ),
                                            cmp("update"),
                                            cmp("do_nothing"),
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
                                            strs_eq(
                                                builder.field(builder.use("n"), "fields_old_ids"),
                                                library.g(builder.field(builder.use("o"), "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    cmp("recreate"),
                                    library.cond(
                                        changed(
                                            library.g(builder.field(builder.use("n"), "def"), "id"),
                                            library.g(builder.field(builder.use("o"), "def"), "id"),
                                        ),
                                        cmp("update"),
                                        cmp("do_nothing"),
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
                                                "ctype_eq",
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
                                                    library.ret(cmp("recreate")),
                                                ),
                                            ),
                                            library.false(),
                                        ),
                                    ),
                                    cmp("recreate"),
                                    library.cond(
                                        changed(
                                            library.g(builder.field(builder.use("n"), "def"), "id"),
                                            library.g(builder.field(builder.use("o"), "def"), "id"),
                                        ),
                                        cmp("update"),
                                        cmp("do_nothing"),
                                    ),
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def same_table(x):
        return library.eq(builder.field(x, "table_id"), library.g(builder.use("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra, guard=None):
            cond = same_table(builder.use("x"))
            if guard is not None:
                cond = library.and_(cond, guard)
            return (
                kind,
                library.cond(
                    cond, library.block_value(*extra, library.none("node")), library.some("node", library.a(1))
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

    def scope(n):
        return library.cond(
            library.a(1),
            builder.field(n, "table_id"),
            library.option_or(builder.field(n, "table_renamed_from"), "trf", builder.field(n, "table_id")),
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
            ("init", ("list", "str")),
            ("get_version", "str"),
            ("set_version", "str"),
            ("versions", ("list", "migration_version")),
        ],
    )
    library.union("migration_res", [("ok", "migration"), ("err", ("list", "str"))])

    def err_one(msg):
        return library.variant("migration_res", "err", library.new_list("str", msg))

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
                        "migrate_ctx",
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
                                library.some(("list", "gentry"), library.call("to_migrate_nodes", builder.use("pvv"))),
                            ),
                            ("none", library.none(("list", "gentry"))),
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
                            "init",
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
