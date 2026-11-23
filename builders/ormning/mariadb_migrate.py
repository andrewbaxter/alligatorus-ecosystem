"""good-ormning-mariadb.atz, migration part: the node operations of `mariadb/graph/*.rs` and `migrate`, the migration
half of the crate's `generate` (good-ormning's `mariadb/mod.rs`: the per-version field/key checks, the graph
migration, the statement hash that lets an interrupted migration resume, the version table SQL)."""

from ..eco_mb import entry
from . import migrate_common
from .common import contains, find, sorted_put
from .mariadb_schema import TEMPORAL
from .schema_common import GID_CONSTRAINT, GID_FIELD, GID_INDEX, GID_TABLE, SEP, gid

CLAUSES = ("list", ("list", "str"))


def declare(L):
    builder, mb = L.builder, L.module_builder

    def tok():
        return L.call("tokens_new")

    def ts(t, text):
        return L.m(t, "s", L.s(text) if isinstance(text, str) else text)

    def tid(t, x):
        return L.m(t, "id", x)

    def ctx(field):
        return L.g(L.a(0), field)

    def one(text):
        """A clause list holding the single clause `text`."""
        return L.new_list(("list", "str"), L.new_list("str", text))

    def fk_actions(t, fk):
        out = []
        for which, clause in [("on_delete", "on delete"), ("on_update", "on update")]:
            out.append(
                builder.match_of(
                    builder.field(fk, which),
                    "act_" + which,
                    builder.sequence(),
                    (
                        "some",
                        builder.sequence(ts(t, clause), ts(t, L.call("fk_action_sql", builder.use("act_" + which)))),
                    ),
                )
            )
        return builder.sequence(*out)

    def fk_refs(t, fk):
        """`( locals ) references `remote` ( remotes )` and the actions."""
        return builder.sequence(
            ts(t, "("),
            migrate_common.comma_ids(L, t, builder.field(fk, "fields"), "lf", lambda pr: L.at(pr, 0)),
            ts(t, ") references"),
            tid(t, builder.call_method(ctx("table_sql_names"), "get", builder.field(fk, "remote_table"))),
            ts(t, "("),
            migrate_common.comma_ids(L, t, builder.field(fk, "fields"), "rf", lambda pr: L.at(pr, 1)),
            ts(t, ")"),
            fk_actions(t, fk),
        )

    # ---- field

    L.func(
        "column_definition",
        ("tup", "migrate_ctx", "str", "field"),
        "str",
        lambda: [
            builder.let("path", L.new_list("str", L.cat(L.a(1), ".", L.g(L.a(2), "id")))),
            builder.let("ft", L.g(L.a(2), "type")),
            builder.let("out", tok()),
            ts(builder.use("out"), L.call("to_sql_type", builder.use("ft"))),
            L.ifel(
                builder.field(builder.use("ft"), "type", "opt"),
                [ts(builder.use("out"), "null")],
                [ts(builder.use("out"), "not null")],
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
                            L.call(
                                "migration_default_sql",
                                builder.tuple(L.a(0), builder.use("path"), L.a(1), L.a(2), builder.use("d")),
                            ),
                        ),
                        ts(builder.use("out"), "default ("),
                        ts(builder.use("out"), builder.use("dsql")),
                        ts(builder.use("out"), ")"),
                    ),
                ),
            ),
            L.ret(L.m(builder.use("out"), "text")),
        ],
    )

    def opt_eq(a, b, name, eqf):
        return L.match(
            a,
            name + "a",
            [
                (
                    "some",
                    L.match(
                        b,
                        name + "b",
                        [("some", eqf(builder.use(name + "a"), builder.use(name + "b"))), ("none", L.false())],
                    ),
                ),
                ("none", L.is_tag(b, ["none"])),
            ],
        )

    def variant_eq(x, y):
        from .mariadb_schema import VARIANTS

        return L.match(x, "_", [(v, L.is_tag(y, [v])) for v in VARIANTS])

    L.func(
        "column_changed",
        ("tup", "node_field", "node_field"),
        "bool",
        lambda: [
            builder.let("t", L.g(builder.field(L.a(0), "def"), "type")),
            builder.let("ot", L.g(builder.field(L.a(1), "def"), "type")),
            L.ret(
                L.or_(
                    L.not_(
                        L.eq(
                            builder.field(builder.use("t"), "type", "opt"),
                            builder.field(builder.use("ot"), "type", "opt"),
                        )
                    ),
                    L.not_(
                        L.call(
                            "prim_eq",
                            builder.tuple(
                                builder.field(builder.use("t"), "type", "type", "type"),
                                builder.field(builder.use("ot"), "type", "type", "type"),
                            ),
                        )
                    ),
                    L.not_(
                        L.eq(
                            builder.field(builder.use("t"), "auto_increment"),
                            builder.field(builder.use("ot"), "auto_increment"),
                        )
                    ),
                    L.not_(
                        L.call(
                            "opt_expr_eq",
                            builder.tuple(
                                builder.field(builder.use("t"), "default"), builder.field(builder.use("ot"), "default")
                            ),
                        )
                    ),
                    L.not_(
                        opt_eq(
                            builder.field(builder.use("t"), "max_len"),
                            builder.field(builder.use("ot"), "max_len"),
                            "ml",
                            L.eq,
                        )
                    ),
                    L.not_(
                        opt_eq(
                            builder.field(builder.use("t"), "precision"),
                            builder.field(builder.use("ot"), "precision"),
                            "pr",
                            L.eq,
                        )
                    ),
                    L.not_(
                        opt_eq(
                            builder.field(builder.use("t"), "scale"),
                            builder.field(builder.use("ot"), "scale"),
                            "sc",
                            L.eq,
                        )
                    ),
                    L.not_(
                        opt_eq(
                            builder.field(builder.use("t"), "variant"),
                            builder.field(builder.use("ot"), "variant"),
                            "va",
                            variant_eq,
                        )
                    ),
                )
            ),
        ],
    )

    def def_id(n):
        return L.g(builder.field(n, "def"), "id")

    L.func(
        "field_create_clauses",
        ("tup", "migrate_ctx", "node_field"),
        CLAUSES,
        lambda: [
            builder.let(
                "definition",
                L.call(
                    "column_definition",
                    builder.tuple(L.a(0), builder.field(L.a(1), "table_id"), builder.field(L.a(1), "def")),
                ),
            ),
            builder.let("c", tok()),
            ts(builder.use("c"), "add column if not exists"),
            tid(builder.use("c"), def_id(L.a(1))),
            ts(builder.use("c"), builder.use("definition")),
            L.ret(one(L.m(builder.use("c"), "text"))),
        ],
    )
    L.func(
        "field_delete_clauses",
        "node_field",
        CLAUSES,
        lambda: [
            builder.let("c", tok()),
            ts(builder.use("c"), "drop column if exists"),
            tid(builder.use("c"), def_id(builder.use("arg"))),
            L.ret(one(L.m(builder.use("c"), "text"))),
        ],
    )
    L.func(
        "field_update_clauses",
        ("tup", "migrate_ctx", "node_field", "node_field", "bool"),
        CLAUSES,
        lambda: [
            builder.let("new", L.a(1)),
            builder.let("old", L.a(2)),
            builder.let("renamed", L.not_(L.eq(def_id(builder.use("new")), def_id(builder.use("old"))))),
            builder.let("changed", L.call("column_changed", builder.tuple(builder.use("new"), builder.use("old")))),
            builder.let("out", L.new_list(("list", "str"))),
            L.if_(
                L.and_(L.a(3), builder.use("renamed"), builder.use("changed")),
                builder.let(
                    "definition",
                    L.call(
                        "column_definition",
                        builder.tuple(
                            L.a(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("c", tok()),
                ts(builder.use("c"), "change column if exists"),
                tid(builder.use("c"), def_id(builder.use("old"))),
                tid(builder.use("c"), def_id(builder.use("new"))),
                ts(builder.use("c"), builder.use("definition")),
                L.push(builder.use("out"), L.new_list("str", L.m(builder.use("c"), "text"))),
                L.ret(builder.use("out")),
            ),
            L.if_(
                builder.use("renamed"),
                builder.let("c", tok()),
                ts(builder.use("c"), "rename column if exists"),
                tid(builder.use("c"), def_id(builder.use("old"))),
                ts(builder.use("c"), "to"),
                tid(builder.use("c"), def_id(builder.use("new"))),
                L.push(builder.use("out"), L.new_list("str", L.m(builder.use("c"), "text"))),
            ),
            L.if_(
                builder.use("changed"),
                builder.let(
                    "definition",
                    L.call(
                        "column_definition",
                        builder.tuple(
                            L.a(0),
                            builder.field(builder.use("new"), "table_id"),
                            builder.field(builder.use("new"), "def"),
                        ),
                    ),
                ),
                builder.let("c", tok()),
                ts(builder.use("c"), "modify column if exists"),
                tid(builder.use("c"), def_id(builder.use("new"))),
                ts(builder.use("c"), builder.use("definition")),
                L.push(builder.use("out"), L.new_list("str", L.m(builder.use("c"), "text"))),
            ),
            L.ret(builder.use("out")),
        ],
    )

    # ---- index

    L.func(
        "index_create_clauses",
        ("tup", "migrate_ctx", "node_index", "bool"),
        CLAUSES,
        lambda: [
            builder.let("d", builder.field(L.a(1), "def")),
            builder.let("out", L.new_list("str")),
            L.if_(
                L.a(2),
                builder.let("drop", tok()),
                ts(builder.use("drop"), "drop index if exists"),
                tid(builder.use("drop"), L.g(builder.use("d"), "id")),
                L.push(builder.use("out"), L.m(builder.use("drop"), "text")),
            ),
            builder.let("c", tok()),
            ts(builder.use("c"), "add"),
            L.if_(L.g(builder.use("d"), "unique"), ts(builder.use("c"), "unique")),
            ts(builder.use("c"), "index"),
            L.if_(L.not_(L.a(2)), ts(builder.use("c"), "if not exists")),
            tid(builder.use("c"), L.g(builder.use("d"), "id")),
            ts(builder.use("c"), "("),
            migrate_common.comma_ids(L, builder.use("c"), L.g(builder.use("d"), "fields"), "xf", lambda k: k),
            ts(builder.use("c"), ")"),
            L.push(builder.use("out"), L.m(builder.use("c"), "text")),
            L.ret(L.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    L.func(
        "index_delete_clauses",
        "node_index",
        CLAUSES,
        lambda: [
            builder.let("c", tok()),
            ts(builder.use("c"), "drop index if exists"),
            tid(builder.use("c"), def_id(builder.use("arg"))),
            L.ret(one(L.m(builder.use("c"), "text"))),
        ],
    )
    L.func(
        "index_update_clauses",
        ("tup", "node_index", "node_index"),
        CLAUSES,
        lambda: [
            L.if_(L.eq(def_id(L.a(0)), def_id(L.a(1))), L.ret(L.new_list(("list", "str")))),
            builder.let("c", tok()),
            ts(builder.use("c"), "rename index if exists"),
            tid(builder.use("c"), def_id(L.a(1))),
            ts(builder.use("c"), "to"),
            tid(builder.use("c"), def_id(L.a(0))),
            L.ret(one(L.m(builder.use("c"), "text"))),
        ],
    )

    # ---- constraint

    L.func(
        "constraint_create_clauses",
        ("tup", "migrate_ctx", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            builder.let("d", builder.field(L.a(1), "def")),
            builder.let("out", L.new_list("str")),
            builder.let("c", tok()),
            builder.match_of(
                L.g(builder.use("d"), "type"),
                "ct",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("drop", tok()),
                        ts(builder.use("drop"), "drop index if exists"),
                        tid(builder.use("drop"), L.s("PRIMARY")),
                        L.push(builder.use("out"), L.m(builder.use("drop"), "text")),
                        ts(builder.use("c"), "add primary key ("),
                        migrate_common.comma_ids(
                            L, builder.use("c"), builder.field(builder.use("ct"), "fields"), "pf", lambda k: k
                        ),
                        ts(builder.use("c"), ")"),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        L.if_(
                            L.a(2),
                            builder.let("drop", tok()),
                            ts(builder.use("drop"), "drop foreign key if exists"),
                            tid(builder.use("drop"), L.g(builder.use("d"), "id")),
                            L.push(builder.use("out"), L.m(builder.use("drop"), "text")),
                        ),
                        ts(builder.use("c"), "add constraint"),
                        tid(builder.use("c"), L.g(builder.use("d"), "id")),
                        ts(builder.use("c"), "foreign key"),
                        L.if_(L.not_(L.a(2)), ts(builder.use("c"), "if not exists")),
                        fk_refs(builder.use("c"), builder.use("ct")),
                    ),
                ),
            ),
            L.push(builder.use("out"), L.m(builder.use("c"), "text")),
            L.ret(L.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    L.func(
        "constraint_delete_clauses",
        "node_constraint",
        CLAUSES,
        lambda: [
            builder.let("out", L.new_list("str")),
            builder.match_of(
                L.g(builder.field(builder.use("arg"), "def"), "type"),
                "_",
                None,
                (
                    "primary_key",
                    builder.sequence(
                        builder.let("c", tok()),
                        ts(builder.use("c"), "drop index if exists"),
                        tid(builder.use("c"), L.s("PRIMARY")),
                        L.push(builder.use("out"), L.m(builder.use("c"), "text")),
                    ),
                ),
                (
                    "foreign_key",
                    builder.sequence(
                        builder.let("c", tok()),
                        ts(builder.use("c"), "drop foreign key if exists"),
                        tid(builder.use("c"), def_id(builder.use("arg"))),
                        L.push(builder.use("out"), L.m(builder.use("c"), "text")),
                        builder.let("c2", tok()),
                        ts(builder.use("c2"), "drop index if exists"),
                        tid(builder.use("c2"), def_id(builder.use("arg"))),
                        L.push(builder.use("out"), L.m(builder.use("c2"), "text")),
                    ),
                ),
            ),
            L.ret(L.new_list(("list", "str"), builder.use("out"))),
        ],
    )
    L.func(
        "constraint_update_clauses",
        ("tup", "migrate_ctx", "node_constraint", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            L.if_(L.eq(def_id(L.a(1)), def_id(L.a(2))), L.ret(L.new_list(("list", "str")))),
            L.ret(
                L.match(
                    L.g(builder.field(L.a(1), "def"), "type"),
                    "_",
                    [
                        ("primary_key", L.new_list(("list", "str"))),
                        (
                            "foreign_key",
                            L.val(
                                builder.let("out", L.new_list(("list", "str"))),
                                L.each(
                                    L.call("constraint_delete_clauses", L.a(2)),
                                    "x",
                                    L.push(builder.use("out"), builder.use("x")),
                                ),
                                L.each(
                                    L.call("constraint_create_clauses", builder.tuple(L.a(0), L.a(1), L.a(3))),
                                    "x",
                                    L.push(builder.use("out"), builder.use("x")),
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
        n = L.a(1)
        d = L.g(n, "def")
        t = builder.use("t")
        return [
            builder.let("t", tok()),
            ts(t, "create table if not exists"),
            tid(t, L.g(d, "id")),
            ts(t, "("),
            L.cell("first", L.true()),
            L.each(
                L.g(d, "fields"),
                "f",
                L.if_(L.not_(L.cv("first")), ts(t, ",")),
                L.cset("first", L.false()),
                tid(t, L.g(builder.use("f"), "id")),
                ts(t, L.call("column_definition", builder.tuple(L.a(0), L.g(n, "table_id"), builder.use("f")))),
            ),
            L.each(
                L.g(n, "constraints"),
                "c",
                builder.module_builder.labeled(
                    "cl",
                    builder.sequence(
                        builder.match_of(
                            L.g(builder.use("c"), "type"),
                            "fkc",
                            builder.sequence(),
                            (
                                "foreign_key",
                                L.if_(
                                    L.not_(L.eq(builder.field(builder.use("fkc"), "remote_table"), L.g(n, "table_id"))),
                                    builder.module_builder.return_label("cl"),
                                ),
                            ),
                        ),
                        L.if_(L.not_(L.cv("first")), ts(t, ",")),
                        L.cset("first", L.false()),
                        builder.match_of(
                            L.g(builder.use("c"), "type"),
                            "ct",
                            None,
                            (
                                "primary_key",
                                builder.sequence(
                                    ts(t, "primary key ("),
                                    migrate_common.comma_ids(
                                        L, t, builder.field(builder.use("ct"), "fields"), "pf", lambda k: k
                                    ),
                                    ts(t, ")"),
                                ),
                            ),
                            (
                                "foreign_key",
                                builder.sequence(
                                    ts(t, "constraint"),
                                    tid(t, L.g(builder.use("c"), "id")),
                                    ts(t, "foreign key"),
                                    fk_refs(t, builder.use("ct")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.each(
                L.g(n, "indices"),
                "ix",
                L.if_(L.not_(L.cv("first")), ts(t, ",")),
                L.cset("first", L.false()),
                L.if_(L.g(builder.use("ix"), "unique"), ts(t, "unique")),
                ts(t, "index"),
                tid(t, L.g(builder.use("ix"), "id")),
                ts(t, "("),
                migrate_common.comma_ids(L, t, L.g(builder.use("ix"), "fields"), "xf", lambda k: k),
                ts(t, ")"),
            ),
            ts(t, ")"),
            L.push(ctx("statements"), L.m(t, "text")),
        ]

    L.func("table_create", ("tup", "migrate_ctx", "node_table"), None, table_create)
    L.func(
        "table_delete",
        ("tup", "migrate_ctx", "node_table"),
        None,
        lambda: [
            builder.let("t", tok()),
            ts(builder.use("t"), "drop table if exists"),
            tid(builder.use("t"), L.g(L.g(L.a(1), "def"), "id")),
            L.push(ctx("statements"), L.m(builder.use("t"), "text")),
        ],
    )
    L.func(
        "table_update",
        ("tup", "migrate_ctx", "node_table", "node_table"),
        None,
        lambda: [
            L.if_(
                L.not_(L.eq(L.g(L.g(L.a(2), "def"), "id"), L.g(L.g(L.a(1), "def"), "id"))),
                builder.let("t", tok()),
                ts(builder.use("t"), "rename table if exists"),
                tid(builder.use("t"), L.g(L.g(L.a(2), "def"), "id")),
                ts(builder.use("t"), "to"),
                tid(builder.use("t"), L.g(L.g(L.a(1), "def"), "id")),
                L.push(ctx("statements"), L.m(builder.use("t"), "text")),
            )
        ],
    )

    # ---- apply

    def child_desc(kind, n):
        return L.cat(kind + " ", builder.field(n, "table_id"), ".", def_id(n))

    L.func(
        "rename_pair",
        ("tup", "node", "node"),
        ("opt", ("tup", "str", "str")),
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "nw",
                    [
                        (
                            kind,
                            L.match(
                                L.a(1),
                                "od",
                                [
                                    (
                                        kind,
                                        L.some(
                                            ("tup", "str", "str"),
                                            builder.tuple(
                                                (
                                                    L.cat("table ", L.g(L.g(builder.use("od"), "def"), "id"))
                                                    if kind == "table"
                                                    else child_desc(label, builder.use("od"))
                                                ),
                                                (
                                                    L.cat("table ", L.g(L.g(builder.use("nw"), "def"), "id"))
                                                    if kind == "table"
                                                    else child_desc(label, builder.use("nw"))
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                                L.none(("tup", "str", "str")),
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

    def describe(n):
        return L.match(
            n,
            "dn",
            [
                ("table", L.cat("table ", L.g(L.g(builder.use("dn"), "def"), "id"))),
                ("field", child_desc("field", builder.use("dn"))),
                ("constraint", child_desc("constraint", builder.use("dn"))),
                ("index", child_desc("index", builder.use("dn"))),
            ],
        )

    no_table = lambda: builder.tuple(L.s(""), L.new_list(("list", "str")))  # noqa: E731

    L.func(
        "op_clauses",
        ("tup", "migrate_ctx", "op", "bool"),
        ("tup", "str", CLAUSES),
        lambda: [
            L.ret(
                L.match(
                    L.a(1),
                    "o",
                    [
                        (
                            "create",
                            L.match(
                                builder.use("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call("field_create_clauses", builder.tuple(L.a(0), builder.use("x"))),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call(
                                                "index_create_clauses", builder.tuple(L.a(0), builder.use("x"), L.a(2))
                                            ),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call(
                                                "constraint_create_clauses",
                                                builder.tuple(L.a(0), builder.use("x"), L.a(2)),
                                            ),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "delete",
                            L.match(
                                builder.use("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call("field_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                    (
                                        "index",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call("index_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        builder.tuple(
                                            builder.field(builder.use("x"), "table_id"),
                                            L.call("constraint_delete_clauses", builder.use("x")),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "update",
                            L.match(
                                builder.field(builder.use("o"), "new"),
                                "nw",
                                [
                                    (
                                        "field",
                                        L.match(
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "field",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        L.call(
                                                            "field_update_clauses",
                                                            builder.tuple(
                                                                L.a(0), builder.use("nw"), builder.use("od"), L.a(2)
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
                                        L.match(
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "index",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        L.call(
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
                                        L.match(
                                            builder.field(builder.use("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "constraint",
                                                    builder.tuple(
                                                        builder.field(builder.use("nw"), "table_id"),
                                                        L.call(
                                                            "constraint_update_clauses",
                                                            builder.tuple(
                                                                L.a(0), builder.use("nw"), builder.use("od"), L.a(2)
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

    def err(msg):
        return L.m(ctx("errs"), "err", builder.tuple(L.new_list("str"), msg))

    L.func(
        "node_apply",
        ("tup", "migrate_ctx", ("list", "op")),
        None,
        lambda: [
            L.if_(
                L.eq(L.len_(L.a(1)), L.int_(1)),
                builder.match_of(
                    L.get(L.a(1), L.int_(0)),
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
                                    L.call("table_create", builder.tuple(L.a(0), builder.use("n0"))), L.ret0()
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
                                    L.call("table_delete", builder.tuple(L.a(0), builder.use("n0"))), L.ret0()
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
                                            L.call(
                                                "table_update",
                                                builder.tuple(L.a(0), builder.use("n0"), builder.use("o0")),
                                            ),
                                            L.ret0(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("merged", L.lt(L.int_(1), L.len_(L.a(1)))),
            builder.let("renamed_from", L.new_list("str")),
            builder.let("renames", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(1),
                "op",
                builder.match_of(
                    builder.use("op"),
                    "u",
                    builder.sequence(),
                    (
                        "update",
                        builder.match_of(
                            L.call(
                                "rename_pair",
                                builder.tuple(
                                    builder.field(builder.use("u"), "new"), builder.field(builder.use("u"), "old")
                                ),
                            ),
                            "pr",
                            builder.sequence(),
                            (
                                "some",
                                L.if_(
                                    L.not_(L.eq(L.at(builder.use("pr"), 0), L.at(builder.use("pr"), 1))),
                                    L.push(builder.use("renamed_from"), L.at(builder.use("pr"), 0)),
                                    L.push(builder.use("renames"), builder.use("pr")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.cell("swap", L.false()),
            L.each(
                builder.use("renames"),
                "rn",
                L.if_(
                    contains(L, builder.use("renamed_from"), lambda x: x, L.at(builder.use("rn"), 1)),
                    L.cset("swap", L.true()),
                ),
            ),
            L.if_(
                L.and_(builder.use("merged"), L.cv("swap")),
                builder.let("parts", L.new_list("str")),
                L.each(
                    builder.use("renames"),
                    "rn",
                    L.push(builder.use("parts"), L.cat(L.at(builder.use("rn"), 0), " to ", L.at(builder.use("rn"), 1))),
                ),
                err(
                    L.cat(
                        "These renames swap names, which can't be done safely in one migration step; rename through a"
                        " temporary name in an intermediate version instead: ",
                        L.join(builder.use("parts"), ", "),
                    )
                ),
                L.ret0(),
            ),
            L.cell("table_id", L.none("str")),
            builder.let("statements", L.new_list(("list", "str"))),
            L.each(
                L.a(1),
                "op",
                builder.let(
                    "oc", L.call("op_clauses", builder.tuple(L.a(0), builder.use("op"), builder.use("merged")))
                ),
                builder.let("otid", L.at(builder.use("oc"), 0)),
                L.if_(
                    L.or_(
                        L.eq(builder.use("otid"), L.s("")),
                        L.match(
                            L.cv("table_id"),
                            "ct",
                            [("some", L.not_(L.eq(builder.use("ct"), builder.use("otid")))), ("none", L.false())],
                        ),
                    ),
                    builder.let("parts", L.new_list("str")),
                    L.each(
                        L.a(1),
                        "dop",
                        L.push(
                            builder.use("parts"),
                            L.match(
                                builder.use("dop"),
                                "o",
                                [
                                    ("create", L.cat("create ", describe(builder.use("o")))),
                                    ("delete", L.cat("delete ", describe(builder.use("o")))),
                                    ("update", L.cat("update ", describe(builder.field(builder.use("o"), "new")))),
                                ],
                            ),
                        ),
                    ),
                    err(
                        L.cat(
                            "These schema changes depend on each other and MariaDB can only make them together within"
                            " one table, split them across versions: ",
                            L.join(builder.use("parts"), ", "),
                        )
                    ),
                    L.ret0(),
                ),
                L.if_(L.is_tag(L.cv("table_id"), ["none"]), L.cset("table_id", L.some("str", builder.use("otid")))),
                L.each(L.at(builder.use("oc"), 1), "cl", L.push(builder.use("statements"), builder.use("cl"))),
            ),
            L.if_(L.is_tag(L.cv("table_id"), ["none"]), L.ret0()),
            builder.let("t_id", L.unwrap(L.cv("table_id"), "table id missing")),
            L.cell("groups", builder.use("statements")),
            L.if_(
                builder.use("merged"),
                builder.let("flat", L.new_list("str")),
                L.each(
                    builder.use("statements"),
                    "cl",
                    L.each(
                        builder.use("cl"),
                        "c",
                        L.if_(
                            L.not_(contains(L, builder.use("flat"), lambda x: x, builder.use("c"))),
                            L.push(builder.use("flat"), builder.use("c")),
                        ),
                    ),
                ),
                L.cset("groups", L.new_list(("list", "str"), builder.use("flat"))),
            ),
            L.each(
                L.cv("groups"),
                "cl",
                builder.let("t", tok()),
                ts(builder.use("t"), "alter table"),
                tid(builder.use("t"), builder.use("t_id")),
                L.cell("first", L.true()),
                L.each(
                    builder.use("cl"),
                    "c",
                    L.if_(L.not_(L.cv("first")), ts(builder.use("t"), ",")),
                    L.cset("first", L.false()),
                    ts(builder.use("t"), builder.use("c")),
                ),
                L.push(ctx("statements"), L.m(builder.use("t"), "text")),
            ),
        ],
    )

    # ---- comparisons

    def strs_eq(a, b):
        return L.call("strs_eq", builder.tuple(a, b))

    L.func(
        "strs_eq",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(L.eq(L.get(L.a(0), builder.use("i")), L.get(L.a(1), builder.use("i")))), L.ret(L.false())),
            ),
            L.ret(L.true()),
        ],
    )
    L.func(
        "pairs_eq",
        ("tup", ("list", ("tup", "str", "str")), ("list", ("tup", "str", "str"))),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                builder.let("x", L.get(L.a(0), builder.use("i"))),
                builder.let("y", L.get(L.a(1), builder.use("i"))),
                L.if_(
                    L.not_(
                        L.and_(
                            L.eq(L.at(builder.use("x"), 0), L.at(builder.use("y"), 0)),
                            L.eq(L.at(builder.use("x"), 1), L.at(builder.use("y"), 1)),
                        )
                    ),
                    L.ret(L.false()),
                ),
            ),
            L.ret(L.true()),
        ],
    )
    L.func(
        "ctype_eq",
        ("tup", "ctype", "ctype"),
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "x",
                    [
                        (
                            "primary_key",
                            L.match(
                                L.a(1),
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
                                L.false(),
                            ),
                        ),
                        (
                            "foreign_key",
                            L.match(
                                L.a(1),
                                "y",
                                [
                                    (
                                        "foreign_key",
                                        L.and_(
                                            L.call(
                                                "pairs_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "fields"),
                                                    builder.field(builder.use("y"), "fields"),
                                                ),
                                            ),
                                            L.call(
                                                "fk_action_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "on_delete"),
                                                    builder.field(builder.use("y"), "on_delete"),
                                                ),
                                            ),
                                            L.call(
                                                "fk_action_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "on_update"),
                                                    builder.field(builder.use("y"), "on_update"),
                                                ),
                                            ),
                                            L.eq(
                                                builder.field(builder.use("x"), "remote_table"),
                                                builder.field(builder.use("y"), "remote_table"),
                                            ),
                                        ),
                                    )
                                ],
                                L.false(),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def created(key):
        return builder.call_method(L.a(2), "has", key)

    def cmp(tag):
        return L.var("cmp", tag)

    def same_kind(kind, body):
        return L.match(L.a(1), "o", [(kind, body)], L.panic("compare across node kinds"))

    n, o = builder.use("n"), builder.use("o")
    L.func(
        "node_compare",
        ("tup", "node", "node", ("map", "str", "int_box")),
        "cmp",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "n",
                    [
                        (
                            "table",
                            same_kind(
                                "table",
                                L.cond(
                                    L.not_(L.eq(L.g(L.g(o, "def"), "id"), L.g(L.g(n, "def"), "id"))),
                                    cmp("update"),
                                    cmp("do_nothing"),
                                ),
                            ),
                        ),
                        (
                            "field",
                            same_kind(
                                "field",
                                L.cond(
                                    created(gid(L, GID_TABLE, builder.field(n, "table_id"))),
                                    cmp("recreate"),
                                    L.cond(
                                        L.or_(
                                            L.not_(L.eq(def_id(n), def_id(o))),
                                            L.not_(L.eq(builder.field(n, "table_id"), builder.field(o, "table_id"))),
                                            L.call("column_changed", builder.tuple(n, o)),
                                        ),
                                        cmp("update"),
                                        cmp("do_nothing"),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "index",
                            same_kind(
                                "index",
                                L.cond(
                                    L.or_(
                                        created(gid(L, GID_TABLE, builder.field(n, "table_id"))),
                                        L.not_(
                                            L.eq(
                                                L.g(builder.field(n, "def"), "unique"),
                                                L.g(builder.field(o, "def"), "unique"),
                                            )
                                        ),
                                        L.not_(
                                            strs_eq(
                                                builder.field(n, "fields_old_ids"),
                                                L.g(builder.field(o, "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(L.not_(L.eq(def_id(n), def_id(o))), cmp("update"), cmp("do_nothing")),
                                ),
                            ),
                        ),
                        (
                            "constraint",
                            same_kind(
                                "constraint",
                                L.cond(
                                    L.or_(
                                        created(gid(L, GID_TABLE, builder.field(n, "table_id"))),
                                        L.not_(
                                            L.call(
                                                "ctype_eq",
                                                builder.tuple(
                                                    builder.field(n, "type_old_ids"),
                                                    L.g(builder.field(o, "def"), "type"),
                                                ),
                                            )
                                        ),
                                        L.val(
                                            L.cell("any_created", L.false()),
                                            L.each(
                                                builder.field(n, "remote_keys"),
                                                "rk",
                                                L.if_(created(builder.use("rk")), L.cset("any_created", L.true())),
                                            ),
                                            L.cv("any_created"),
                                        ),
                                        L.and_(
                                            L.is_tag(L.g(builder.field(n, "def"), "type"), ["foreign_key"]),
                                            L.not_(
                                                strs_eq(
                                                    builder.field(n, "column_types"), builder.field(o, "column_types")
                                                )
                                            ),
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(L.not_(L.eq(def_id(n), def_id(o))), cmp("update"), cmp("do_nothing")),
                                ),
                            ),
                        ),
                    ],
                )
            )
        ],
    )

    def same_table(x):
        return L.eq(builder.field(x, "table_id"), L.g(builder.use("root"), "table_id"))

    def coalesce(create):
        x = builder.use("x")
        absorbed_constraint = L.and_(
            same_table(x),
            L.match(
                L.g(builder.field(x, "def"), "type"),
                "cty",
                [
                    ("primary_key", L.true()),
                    (
                        "foreign_key",
                        L.eq(builder.field(builder.use("cty"), "remote_table"), L.g(builder.use("root"), "table_id")),
                    ),
                ],
            ),
        )

        def absorb(cond, extra):
            return L.cond(cond, L.val(*extra, L.none("node")), L.some("node", L.a(1)))

        cases = [
            ("field", absorb(same_table(x), [])),
            (
                "constraint",
                absorb(
                    absorbed_constraint,
                    [L.m(builder.use("root"), "put_constraint", builder.field(x, "def"))] if create else [],
                ),
            ),
            (
                "index",
                absorb(
                    same_table(x), [L.m(builder.use("root"), "put_index", builder.field(x, "def"))] if create else []
                ),
            ),
            ("table", L.some("node", L.a(1))),
        ]
        return [L.ret(L.match(L.a(0), "root", [("table", L.match(L.a(1), "x", cases))], L.some("node", L.a(1))))]

    L.func("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    L.func("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))

    def scope(x):
        # the crate's `names` scope: the current table id for the old names, the old one for the new names
        return L.cond(
            L.a(1),
            builder.field(x, "table_id"),
            L.opt_or(builder.field(x, "table_renamed_from"), "trf", builder.field(x, "table_id")),
        )

    L.func(
        "node_names",
        ("tup", "node", "bool"),
        ("list", "str"),
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "n",
                    [
                        ("table", L.new_list("str", L.cat("t", SEP, L.g(L.g(n, "def"), "id")))),
                        ("field", L.new_list("str", L.cat("c", SEP, scope(n), SEP, def_id(n)))),
                        (
                            "constraint",
                            L.match(
                                L.g(builder.field(n, "def"), "type"),
                                "_",
                                [
                                    ("primary_key", L.new_list("str", L.cat("i", SEP, scope(n), SEP, "PRIMARY"))),
                                    (
                                        "foreign_key",
                                        L.new_list(
                                            "str", L.cat("f", SEP, def_id(n)), L.cat("i", SEP, scope(n), SEP, def_id(n))
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        ("index", L.new_list("str", L.cat("i", SEP, scope(n), SEP, def_id(n)))),
                    ],
                )
            )
        ],
    )

    L.func(
        "node_renamed_from",
        "node",
        ("opt", "str"),
        lambda: [
            L.ret(
                L.match(
                    builder.use("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.match(
                                L.g(L.g(n, "def"), "renamed_from"),
                                "rf",
                                [
                                    ("some", L.some("str", gid(L, GID_TABLE, builder.use("rf")))),
                                    ("none", L.none("str")),
                                ],
                            ),
                        ),
                        ("field", migrate_common.child_renamed(L, n, GID_FIELD)),
                        ("constraint", migrate_common.child_renamed(L, n, GID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(L, n, GID_INDEX)),
                    ],
                )
            )
        ],
    )

    # ---- ordering (auto increment columns must stay keyed while they're auto increment)

    PAIR = ("tup", "str", "str")

    def first_with(list_, table):
        return L.cond(
            L.lt(L.int_(0), L.len_(list_)), L.some(PAIR, builder.tuple(table, L.get(list_, L.int_(0)))), L.none(PAIR)
        )

    def old_table(x):
        return L.opt_or(builder.field(x, "table_renamed_from"), "ltrf", builder.field(x, "table_id"))

    L.func(
        "leading_column_new",
        "node",
        ("opt", PAIR),
        lambda: [
            L.ret(
                L.match(
                    builder.use("arg"),
                    "x",
                    [
                        (
                            "index",
                            first_with(builder.field(builder.use("x"), "fields_old_ids"), old_table(builder.use("x"))),
                        ),
                        (
                            "constraint",
                            L.match(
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
                                L.none(PAIR),
                            ),
                        ),
                    ],
                    L.none(PAIR),
                )
            )
        ],
    )
    L.obj(
        "ocol",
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
    L.method("ocol", "set_kept", "()", None, lambda: [builder.module_builder.set(L.inner("kept_key"), L.true())])
    L.method(
        "ocol",
        "or_needed",
        "bool",
        None,
        lambda: [
            builder.module_builder.set(L.inner("needed_before"), L.or_(L.inner("needed_before"), builder.use("arg")))
        ],
    )
    L.func(
        "col_entry",
        ("tup", ("list", "ocol"), "str", "str"),
        "ocol",
        lambda: [
            builder.let("k", L.cat(L.a(1), SEP, L.a(2))),
            builder.match_of(
                find(L, L.a(0), lambda c: L.g(c, "key"), builder.use("k"), "ocol"),
                "c",
                builder.sequence(),
                ("some", L.ret(builder.use("c"))),
            ),
            builder.let(
                "c",
                L.new(
                    "ocol",
                    entry("key", builder.use("k")),
                    entry("kept_key", L.false()),
                    entry("needed_before", L.false()),
                    entry("add_keys", L.new_list("int")),
                    entry("remove_keys", L.new_list("int")),
                    entry("add_need", L.new_list("int")),
                    entry("remove_need", L.new_list("int")),
                ),
            ),
            sorted_put(L, L.a(0), builder.use("c"), lambda c: L.g(c, "key")),
            L.ret(builder.use("c")),
        ],
    )

    def col(table, column):
        return L.call("col_entry", builder.tuple(builder.use("cols"), table, column))

    def field_old_column(x):
        return old_table(x), L.opt_or(L.g(builder.field(x, "def"), "renamed_from"), "frf", def_id(x))

    def auto(x):
        return builder.field(L.g(builder.field(x, "def"), "type"), "auto_increment")

    L.func(
        "node_ordering",
        ("tup", ("list", ("tup", "node", "int")), ("list", "op")),
        ("list", ("tup", "int", "int")),
        lambda: [
            builder.let("cols", L.new_list("ocol")),
            L.each(
                L.a(0),
                "nw",
                builder.let("nn", L.at(builder.use("nw"), 0)),
                builder.let("ni", L.at(builder.use("nw"), 1)),
                builder.match_of(
                    L.call("leading_column_new", builder.use("nn")),
                    "lc",
                    builder.sequence(),
                    (
                        "some",
                        L.if_(
                            L.or_(
                                L.eq(builder.use("ni"), L.int_(-1)),
                                L.is_tag(L.get(L.a(1), builder.use("ni")), ["update"]),
                            ),
                            L.m(col(L.at(builder.use("lc"), 0), L.at(builder.use("lc"), 1)), "set_kept"),
                        ),
                    ),
                ),
                L.if_(
                    L.eq(builder.use("ni"), L.int_(-1)),
                    builder.match_of(
                        builder.use("nn"),
                        "x",
                        builder.sequence(),
                        ("field", L.m(col(*field_old_column(builder.use("x"))), "or_needed", auto(builder.use("x")))),
                    ),
                ),
            ),
            L.range_(
                L.len_(L.a(1)),
                "i",
                builder.match_of(
                    L.get(L.a(1), builder.use("i")),
                    "op",
                    None,
                    (
                        "create",
                        builder.match_of(
                            builder.use("op"),
                            "x",
                            builder.match_of(
                                L.call("leading_column_new", builder.use("op")),
                                "lc",
                                builder.sequence(),
                                (
                                    "some",
                                    L.push(
                                        L.g(col(L.at(builder.use("lc"), 0), L.at(builder.use("lc"), 1)), "add_keys"),
                                        builder.use("i"),
                                    ),
                                ),
                            ),
                            (
                                "field",
                                L.if_(
                                    auto(builder.use("x")),
                                    L.push(L.g(col(*field_old_column(builder.use("x"))), "add_need"), builder.use("i")),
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
                                L.if_(
                                    auto(builder.use("x")),
                                    builder.let(
                                        "dc", col(builder.field(builder.use("x"), "table_id"), def_id(builder.use("x")))
                                    ),
                                    L.m(builder.use("dc"), "or_needed", L.true()),
                                    L.push(L.g(builder.use("dc"), "remove_need"), builder.use("i")),
                                ),
                            ),
                            (
                                "index",
                                L.if_(
                                    L.lt(L.int_(0), L.len_(L.g(builder.field(builder.use("x"), "def"), "fields"))),
                                    L.push(
                                        L.g(
                                            col(
                                                builder.field(builder.use("x"), "table_id"),
                                                L.get(L.g(builder.field(builder.use("x"), "def"), "fields"), L.int_(0)),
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
                                    L.g(builder.field(builder.use("x"), "def"), "type"),
                                    "pk",
                                    builder.sequence(),
                                    (
                                        "primary_key",
                                        L.if_(
                                            L.lt(L.int_(0), L.len_(builder.field(builder.use("pk"), "fields"))),
                                            L.push(
                                                L.g(
                                                    col(
                                                        builder.field(builder.use("x"), "table_id"),
                                                        L.get(builder.field(builder.use("pk"), "fields"), L.int_(0)),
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
                                                col(
                                                    builder.field(builder.use("of"), "table_id"),
                                                    def_id(builder.use("of")),
                                                ),
                                            ),
                                            L.m(builder.use("uc"), "or_needed", auto(builder.use("of"))),
                                            L.if_(
                                                L.and_(auto(builder.use("of")), L.not_(auto(builder.use("nf")))),
                                                L.push(L.g(builder.use("uc"), "remove_need"), builder.use("i")),
                                            ),
                                            L.if_(
                                                L.and_(L.not_(auto(builder.use("of"))), auto(builder.use("nf"))),
                                                L.push(L.g(builder.use("uc"), "add_need"), builder.use("i")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("out", L.new_list(("tup", "int", "int"))),
            L.each(
                builder.use("cols"),
                "c",
                builder.module_builder.labeled(
                    "oc",
                    builder.sequence(
                        L.if_(L.g(builder.use("c"), "kept_key"), builder.module_builder.return_label("oc")),
                        L.if_(
                            L.g(builder.use("c"), "needed_before"),
                            L.each(
                                L.g(builder.use("c"), "remove_keys"),
                                "rm",
                                L.each(
                                    L.g(builder.use("c"), "add_keys"),
                                    "ad",
                                    L.push(builder.use("out"), builder.tuple(builder.use("ad"), builder.use("rm"))),
                                ),
                                L.each(
                                    L.g(builder.use("c"), "remove_need"),
                                    "ad",
                                    L.push(builder.use("out"), builder.tuple(builder.use("ad"), builder.use("rm"))),
                                ),
                            ),
                        ),
                        L.each(
                            L.g(builder.use("c"), "add_need"),
                            "nd",
                            L.each(
                                L.g(builder.use("c"), "add_keys"),
                                "ad",
                                L.push(builder.use("out"), builder.tuple(builder.use("ad"), builder.use("nd"))),
                            ),
                        ),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )

    # ---- the per-version checks of `generate`

    def b2i(x):
        return mb.as_(x, mb.types_int())

    def u2l(x):
        return mb.as_(x, mb.types_long())

    def verr(*parts):
        return L.m(L.a(0), "err", builder.tuple(builder.use("tpath"), L.cat(*parts)))

    def prim_of(field):
        return builder.field(L.g(field, "type"), "type", "type", "type")

    L.func(
        "field_unbounded",
        "field",
        "bool",
        lambda: [
            builder.let("ft", L.g(builder.use("arg"), "type")),
            L.ret(
                L.match(
                    builder.field(builder.use("ft"), "variant"),
                    "v",
                    [
                        (
                            "some",
                            L.is_tag(
                                builder.use("v"),
                                ["tiny_text", "text", "medium_text", "tiny_blob", "blob", "medium_blob"],
                            ),
                        ),
                        (
                            "none",
                            L.and_(
                                L.is_tag(builder.field(builder.use("ft"), "type", "type", "type"), ["string", "bytes"]),
                                L.is_tag(builder.field(builder.use("ft"), "max_len"), ["none"]),
                            ),
                        ),
                    ],
                )
            ),
        ],
    )
    KEY_MSG = (
        " but has no maximum length; MariaDB needs string and bytes fields to have a maximum length (`max_len`) to be"
        " used in keys"
    )
    L.func(
        "key_fields",
        ("tup", "errs", ("list", "str"), "table", ("list", "str"), "str"),
        None,
        lambda: [
            L.each(
                L.a(3),
                "f",
                builder.match_of(
                    find(L, L.g(L.a(2), "fields"), lambda x: L.g(x, "id"), builder.use("f"), "field"),
                    "fl",
                    builder.sequence(),
                    (
                        "some",
                        L.if_(
                            L.call("field_unbounded", builder.use("fl")),
                            L.m(
                                L.a(0),
                                "err",
                                builder.tuple(
                                    L.a(1), L.cat("Field ", builder.use("f"), " is used in ", L.a(4), KEY_MSG)
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )

    def field_checks():
        f = builder.use("f")
        ft = L.g(f, "type")
        fid = L.g(f, "id")
        base = prim_of(f)
        return [
            builder.let("is_time", L.is_tag(base, [t for t, k in TEMPORAL.items() if k in ("datetime", "time")])),
            builder.let("is_decimal", L.is_tag(base, ["decimal"])),
            builder.match_of(
                builder.field(ft, "precision"),
                "pr0",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("pr", b2i(builder.use("pr0"))),
                        L.ifel(
                            L.and_(builder.use("is_time"), L.lt(L.int_(6), builder.use("pr"))),
                            [
                                verr(
                                    "Field ",
                                    fid,
                                    " has precision ",
                                    L.to_s(builder.use("pr")),
                                    ", but MariaDB's maximum for datetimes and times is 6",
                                )
                            ],
                            [
                                L.ifel(
                                    L.and_(
                                        builder.use("is_decimal"),
                                        L.or_(L.lt(builder.use("pr"), L.int_(1)), L.lt(L.int_(65), builder.use("pr"))),
                                    ),
                                    [
                                        verr(
                                            "Field ",
                                            fid,
                                            " has precision ",
                                            L.to_s(builder.use("pr")),
                                            ", but MariaDB decimals have a precision from 1 to 65",
                                        )
                                    ],
                                    [
                                        L.if_(
                                            L.and_(L.not_(builder.use("is_time")), L.not_(builder.use("is_decimal"))),
                                            verr(
                                                "Field ",
                                                fid,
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
                builder.field(ft, "scale"),
                "sc0",
                builder.sequence(),
                (
                    "some",
                    builder.sequence(
                        builder.let("sc", b2i(builder.use("sc0"))),
                        L.ifel(
                            L.not_(builder.use("is_decimal")),
                            [verr("Field ", fid, " has a scale but isn't a decimal field")],
                            [
                                builder.match_of(
                                    builder.field(ft, "precision"),
                                    "pr1",
                                    None,
                                    (
                                        "some",
                                        L.if_(
                                            L.or_(
                                                L.lt(L.int_(38), builder.use("sc")),
                                                L.lt(b2i(builder.use("pr1")), builder.use("sc")),
                                            ),
                                            verr(
                                                "Field ",
                                                fid,
                                                " has scale ",
                                                L.to_s(builder.use("sc")),
                                                ", but MariaDB decimal scales must be at most 38 and at most the"
                                                " precision",
                                            ),
                                        ),
                                    ),
                                    ("none", verr("Field ", fid, " has a scale but no precision")),
                                )
                            ],
                        ),
                    ),
                ),
            ),
            L.if_(
                builder.field(ft, "auto_increment"),
                L.if_(
                    L.not_(L.is_tag(base, ["i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"])),
                    verr("Field ", fid, " is auto increment but isn't an integer field"),
                ),
                L.if_(builder.field(ft, "type", "opt"), verr("Field ", fid, " is auto increment but optional")),
                L.if_(
                    L.is_some(builder.field(ft, "default")), verr("Field ", fid, " is auto increment but has a default")
                ),
                L.push(builder.use("auto_fields"), fid),
            ),
            builder.let(
                "variant_ok",
                L.match(
                    builder.field(ft, "variant"),
                    "vr",
                    [
                        (
                            "some",
                            L.match(
                                builder.use("vr"),
                                "_",
                                [
                                    ("mediumint", L.is_tag(base, ["i32", "u32"])),
                                    ("year", L.is_tag(base, ["u16"])),
                                    ("timestamp", L.is_tag(base, [t for t, k in TEMPORAL.items() if k == "datetime"])),
                                    ("char", L.is_tag(base, ["string"])),
                                    ("tiny_text", L.is_tag(base, ["string"])),
                                    ("text", L.is_tag(base, ["string"])),
                                    ("medium_text", L.is_tag(base, ["string"])),
                                    ("binary", L.is_tag(base, ["bytes"])),
                                    ("tiny_blob", L.is_tag(base, ["bytes"])),
                                    ("blob", L.is_tag(base, ["bytes"])),
                                    ("medium_blob", L.is_tag(base, ["bytes"])),
                                ],
                            ),
                        ),
                        ("none", L.true()),
                    ],
                ),
            ),
            L.if_(
                L.not_(builder.use("variant_ok")),
                verr(
                    "Field ",
                    fid,
                    " has variant ",
                    L.call("opt_variant_debug", builder.field(ft, "variant")),
                    " which doesn't match its type",
                ),
            ),
            builder.match_of(
                builder.field(ft, "variant"),
                "vr2",
                None,
                (
                    "some",
                    L.ifel(
                        L.is_tag(builder.use("vr2"), ["char", "binary"]),
                        [
                            builder.match_of(
                                builder.field(ft, "max_len"),
                                "ml",
                                builder.sequence(),
                                (
                                    "some",
                                    L.if_(
                                        L.lt(L.long(255), u2l(builder.use("ml"))),
                                        verr("Field ", fid, " is fixed length, which MariaDB limits to 255"),
                                    ),
                                ),
                            )
                        ],
                        [
                            L.if_(
                                L.is_some(builder.field(ft, "max_len")),
                                verr(
                                    "Field ",
                                    fid,
                                    " has a max length, but its type (",
                                    L.call("opt_variant_debug", builder.field(ft, "variant")),
                                    ") doesn't take one",
                                ),
                            )
                        ],
                    ),
                ),
                (
                    "none",
                    L.if_(
                        L.and_(L.is_some(builder.field(ft, "max_len")), L.not_(L.is_tag(base, ["string", "bytes"]))),
                        verr("Field ", fid, " has a max length but isn't a string or bytes field"),
                    ),
                ),
            ),
        ]

    def is_set_null(action, bind):
        return L.match(action, bind, [("some", L.is_tag(builder.use(bind), ["set_null"])), ("none", L.false())])

    def key_fields(fields, what):
        return L.call("key_fields", builder.tuple(L.a(0), builder.use("tpath"), builder.use("t"), fields, what))

    L.func(
        "validate_version",
        ("tup", "errs", ("list", "str"), "version"),
        None,
        lambda: [
            L.each(
                L.g(L.a(2), "tables"),
                "t",
                builder.let(
                    "tpath", L.call("path_push", builder.tuple(L.a(1), L.cat("Table ", L.g(builder.use("t"), "id"))))
                ),
                builder.let("auto_fields", L.new_list("str")),
                L.each(L.g(builder.use("t"), "fields"), "f", *field_checks()),
                L.if_(
                    L.lt(L.int_(1), L.len_(builder.use("auto_fields"))),
                    builder.let("quoted", L.new_list("str")),
                    L.each(
                        builder.use("auto_fields"),
                        "af",
                        L.push(builder.use("quoted"), L.cat('"', builder.use("af"), '"')),
                    ),
                    verr(
                        "MariaDB only allows one auto increment field per table, but this has [",
                        L.join(builder.use("quoted"), ", "),
                        "]",
                    ),
                ),
                builder.let("keyed_first", L.new_list("str")),
                L.each(
                    L.g(builder.use("t"), "constraints"),
                    "c",
                    builder.match_of(
                        L.g(builder.use("c"), "type"),
                        "ct",
                        None,
                        (
                            "primary_key",
                            builder.sequence(
                                key_fields(
                                    builder.field(builder.use("ct"), "fields"),
                                    L.cat("primary key ", L.g(builder.use("c"), "id")),
                                ),
                                L.if_(
                                    L.lt(L.int_(0), L.len_(builder.field(builder.use("ct"), "fields"))),
                                    L.push(
                                        builder.use("keyed_first"),
                                        L.get(builder.field(builder.use("ct"), "fields"), L.int_(0)),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "foreign_key",
                            builder.sequence(
                                builder.let("locals", L.new_list("str")),
                                L.each(
                                    builder.field(builder.use("ct"), "fields"),
                                    "pr",
                                    L.push(builder.use("locals"), L.at(builder.use("pr"), 0)),
                                ),
                                key_fields(builder.use("locals"), L.cat("foreign key ", L.g(builder.use("c"), "id"))),
                                L.if_(
                                    L.or_(
                                        is_set_null(builder.field(builder.use("ct"), "on_delete"), "odl"),
                                        is_set_null(builder.field(builder.use("ct"), "on_update"), "oup"),
                                    ),
                                    L.each(
                                        builder.use("locals"),
                                        "l",
                                        builder.match_of(
                                            find(
                                                L,
                                                L.g(builder.use("t"), "fields"),
                                                lambda x: L.g(x, "id"),
                                                builder.use("l"),
                                                "field",
                                            ),
                                            "lf",
                                            builder.sequence(),
                                            (
                                                "some",
                                                L.if_(
                                                    L.not_(
                                                        builder.field(L.g(builder.use("lf"), "type"), "type", "opt")
                                                    ),
                                                    verr(
                                                        "Foreign key ",
                                                        L.g(builder.use("c"), "id"),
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
                                        L,
                                        L.g(L.a(2), "tables"),
                                        lambda x: L.g(x, "id"),
                                        builder.field(builder.use("ct"), "remote_table"),
                                        "table",
                                    ),
                                    "rt",
                                    builder.sequence(),
                                    (
                                        "some",
                                        L.each(
                                            builder.field(builder.use("ct"), "fields"),
                                            "pr",
                                            builder.match_of(
                                                find(
                                                    L,
                                                    L.g(builder.use("rt"), "fields"),
                                                    lambda x: L.g(x, "id"),
                                                    L.at(builder.use("pr"), 1),
                                                    "field",
                                                ),
                                                "rf",
                                                builder.sequence(),
                                                (
                                                    "some",
                                                    L.if_(
                                                        L.call("field_unbounded", builder.use("rf")),
                                                        verr(
                                                            "Foreign key ",
                                                            L.g(builder.use("c"), "id"),
                                                            " references field ",
                                                            builder.field(builder.use("ct"), "remote_table"),
                                                            ".",
                                                            L.at(builder.use("pr"), 1),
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
                L.each(
                    L.g(builder.use("t"), "indices"),
                    "ix",
                    L.if_(
                        L.not_(L.g(builder.use("ix"), "unique")),
                        key_fields(L.g(builder.use("ix"), "fields"), L.cat("index ", L.g(builder.use("ix"), "id"))),
                    ),
                    L.if_(
                        L.lt(L.int_(0), L.len_(L.g(builder.use("ix"), "fields"))),
                        L.push(builder.use("keyed_first"), L.get(L.g(builder.use("ix"), "fields"), L.int_(0))),
                    ),
                ),
                L.each(
                    builder.use("auto_fields"),
                    "af",
                    L.if_(
                        L.not_(contains(L, builder.use("keyed_first"), lambda x: x, builder.use("af"))),
                        verr(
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

    FNV_OFFSET_HI = 0xCBF29CE4
    FNV_OFFSET_LO = 0x84222325
    FNV_PRIME = 0x100000001B3

    def fnv_step(byte_long):
        return L.cset("h", mb.operator_mul(mb.operator_xor(L.cv("h"), byte_long), L.long(FNV_PRIME)))

    L.func(
        "statements_hash",
        ("list", "str"),
        "str",
        lambda: [
            # built from halves: a 64-bit literal doesn't survive the module's number encoding
            L.cell("h", mb.operator_or(mb.operator_shl(L.long(FNV_OFFSET_HI), L.long(32)), L.long(FNV_OFFSET_LO))),
            L.each(
                builder.use("arg"),
                "st",
                L.each(
                    builder.call(mb.eval_str_utf8(), builder.use("st")),
                    "b",
                    fnv_step(mb.operator_and(mb.as_(builder.use("b"), mb.types_long()), L.long(255))),
                ),
                fnv_step(L.long(0)),
            ),
            builder.let("hex", builder.call(mb.eval_str_utf8(), builder.string("0123456789abcdef"))),
            builder.let("out", builder.list_new(mb.types_byte())),
            L.range_(
                L.int_(16),
                "i",
                builder.let(
                    "nib",
                    mb.operator_and(
                        mb.operator_ushr(
                            L.cv("h"),
                            mb.as_(mb.operator_mul(L.sub(L.int_(15), builder.use("i")), L.int_(4)), mb.types_long()),
                        ),
                        L.long(15),
                    ),
                ),
                L.push(
                    builder.use("out"),
                    L.get(builder.use("hex"), builder.call_method(builder.use("nib"), "wrap", mb.types_int())),
                ),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ],
    )

    # ---- migrate (the migration half of the crate's `generate`)

    L.record("migration_version", [("version", "long"), ("statements", ("list", "str")), ("hash", "str")])
    L.record(
        "migration",
        [
            ("init", ("list", "str")),
            ("lock", "str"),
            ("unlock", "str"),
            ("get_version", "str"),
            ("get_schema_version", "str"),
            ("set_step", "str"),
            ("set_version", "str"),
            ("versions", ("list", "migration_version")),
        ],
    )
    L.union("migration_res", [("ok", "migration"), ("err", ("list", "str"))])

    def err_one(msg):
        return L.var("migration_res", "err", L.new_list("str", msg))

    L.func(
        "migrate",
        ("list", ("tup", "long", "version")),
        "migration_res",
        lambda: [
            L.if_(L.eq(L.len_(builder.use("arg")), L.int_(0)), L.ret(err_one(L.s("No versions provided")))),
            builder.let("seen", L.new_list("long")),
            L.each(
                builder.use("arg"),
                "pv",
                L.each(
                    builder.use("seen"),
                    "sv",
                    L.if_(
                        L.eq(builder.use("sv"), L.at(builder.use("pv"), 0)),
                        L.ret(
                            err_one(
                                L.cat("Version ", L.to_s(L.at(builder.use("pv"), 0)), " was provided multiple times")
                            )
                        ),
                    ),
                ),
                L.push(builder.use("seen"), L.at(builder.use("pv"), 0)),
                L.if_(
                    L.not_(L.g(L.at(builder.use("pv"), 1), "built")),
                    L.panic("Version ", L.to_s(L.at(builder.use("pv"), 0)), " was not built"),
                ),
            ),
            builder.let("errs", L.call("errs_new")),
            builder.let("versions", L.new_list("migration_version")),
            L.cell("prev", L.none("version")),
            L.cell("prev_i", L.none("long")),
            L.each(
                builder.use("arg"),
                "pv",
                builder.let("vi", L.at(builder.use("pv"), 0)),
                builder.let("version", L.at(builder.use("pv"), 1)),
                builder.let("path", L.new_list("str", L.cat("Migration to ", L.to_s(builder.use("vi"))))),
                builder.match_of(
                    L.cv("prev_i"),
                    "pi",
                    builder.sequence(),
                    (
                        "some",
                        L.if_(
                            L.not_(L.eq(builder.use("vi"), L.add(builder.use("pi"), L.long(1)))),
                            L.m(
                                builder.use("errs"),
                                "err",
                                builder.tuple(
                                    builder.use("path"),
                                    L.cat(
                                        "Version numbers are not consecutive (",
                                        L.to_s(builder.use("pi")),
                                        " to ",
                                        L.to_s(builder.use("vi")),
                                        ") - was an intermediate version deleted?",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                L.call(
                    "validate_version", builder.tuple(builder.use("errs"), builder.use("path"), builder.use("version"))
                ),
                builder.let("names", L.new_map("str", "str")),
                L.each(
                    L.g(builder.use("version"), "tables"),
                    "t",
                    builder.call_method(
                        builder.use("names"),
                        "put",
                        builder.tuple(L.g(builder.use("t"), "id"), L.g(builder.use("t"), "id")),
                    ),
                ),
                builder.let(
                    "state",
                    L.new(
                        "migrate_ctx",
                        entry("errs", builder.use("errs")),
                        entry("statements", L.new_list("str")),
                        entry("table_sql_names", builder.use("names")),
                        entry("version", builder.use("version")),
                    ),
                ),
                builder.let("current", L.call("to_migrate_nodes", builder.use("version"))),
                builder.let(
                    "prev_nodes",
                    L.match(
                        L.cv("prev"),
                        "pvv",
                        [
                            ("some", L.some(("list", "gentry"), L.call("to_migrate_nodes", builder.use("pvv")))),
                            ("none", L.none(("list", "gentry"))),
                        ],
                    ),
                ),
                L.call(
                    "migrate_graph",
                    builder.tuple(builder.use("state"), builder.use("prev_nodes"), builder.use("current")),
                ),
                builder.let("stmts", L.g(builder.use("state"), "statements")),
                L.push(
                    builder.use("versions"),
                    L.mk(
                        "migration_version",
                        entry("version", builder.use("vi")),
                        entry("statements", builder.use("stmts")),
                        entry("hash", L.call("statements_hash", builder.use("stmts"))),
                    ),
                ),
                L.cset("prev", L.some("version", builder.use("version"))),
                L.cset("prev_i", L.some("long", builder.use("vi"))),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(builder.use("errs"), "messages"))),
                L.ret(L.var("migration_res", "err", L.g(builder.use("errs"), "messages"))),
            ),
            L.ret(
                L.var(
                    "migration_res",
                    "ok",
                    L.mk(
                        "migration",
                        entry(
                            "init",
                            L.new_list(
                                "str",
                                L.s(
                                    "create table if not exists `__good_version` (`rid` int primary key, `version`"
                                    " bigint not null, `step` bigint not null, `hash` varchar(16) not null)"
                                ),
                                L.s(
                                    "insert into `__good_version` (`rid`, `version`, `step`, `hash`) values (0, -1, 0,"
                                    " '') on duplicate key update `rid` = `rid`"
                                ),
                            ),
                        ),
                        entry("lock", L.s("select get_lock(concat('good_ormning_', md5(database())), 31536000)")),
                        entry("unlock", L.s("select release_lock(concat('good_ormning_', md5(database())))")),
                        entry(
                            "get_version", L.s("select `version`, `step`, `hash` from `__good_version` where `rid` = 0")
                        ),
                        entry("get_schema_version", L.s("select `version` from `__good_version` where `rid` = 0")),
                        entry("set_step", L.s("update `__good_version` set `step` = ?, `hash` = ? where `rid` = 0")),
                        entry(
                            "set_version",
                            L.s("update `__good_version` set `version` = ?, `step` = 0, `hash` = '' where `rid` = 0"),
                        ),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
