"""good-ormning-pg.atz, migration part: the node operations of `pg/graph/*.rs` and `migrate`, the migration half of
the crate's `generate` (good-ormning's `pg/mod.rs`)."""

from ..eco_mb import entry
from . import migrate_common
from .common import find
from .schema_common import GID_CONSTRAINT, GID_FIELD, GID_INDEX, GID_TABLE, SEP, gid


def declare(L):
    builder = L.builder

    def tok():
        return L.call("tokens_new")

    def field_of(table, key):
        return L.unwrap(find(L, L.g(table, "fields"), lambda f: L.g(f, "key"), key, "field"), "field missing")

    def table_of(version, key):
        return L.unwrap(find(L, L.g(version, "tables"), lambda t: L.g(t, "id"), key, "table"), "table missing")

    def ctx(field):
        return L.g(L.a(0), field)

    def push_stmt(t):
        return L.push(ctx("statements"), L.m(t, "text"))

    def ts(t, x):
        return L.m(t, "s", L.s(x) if isinstance(x, str) else x)

    def tid(t, x):
        return L.m(t, "id", x)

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
                    migrate_common.comma_ids(L, t, builder.field(builder.use("ct"), "fields"), "pf", local_of),
                    ts(t, ")"),
                ),
            ),
            (
                "foreign_key",
                builder.sequence(
                    ts(t, "foreign key ("),
                    migrate_common.comma_ids(
                        L, t, builder.field(builder.use("ct"), "fields"), "lf", lambda pr: local_of(L.at(pr, 0))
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
                    migrate_common.comma_ids(
                        L,
                        t,
                        builder.field(builder.use("ct"), "fields"),
                        "rf",
                        lambda pr: remote_of(builder.use("remote"), L.at(pr, 1)),
                    ),
                    ts(t, ")"),
                ),
            ),
        )

    def remote_elsewhere(ctype, table_id):
        """Whether the constraint type is a foreign key to a table other than `table_id`."""
        return L.match(
            ctype,
            "rx",
            [("foreign_key", L.not_(L.eq(builder.field(builder.use("rx"), "remote_table"), table_id)))],
            L.false(),
        )

    # ---- table

    def table_create():
        n = L.a(1)
        d = L.g(n, "def")
        return [
            builder.let("t", tok()),
            ts(builder.use("t"), "create table"),
            tid(builder.use("t"), L.g(d, "id")),
            ts(builder.use("t"), "("),
            L.cell("first", L.true()),
            L.each(
                L.g(d, "fields"),
                "f",
                L.if_(L.not_(L.cv("first")), ts(builder.use("t"), ",")),
                L.cset("first", L.false()),
                tid(builder.use("t"), L.g(builder.use("f"), "id")),
                ts(
                    builder.use("t"),
                    L.call("to_sql_type", builder.field(L.g(builder.use("f"), "type"), "type", "type", "type")),
                ),
                L.if_(
                    L.not_(builder.field(L.g(builder.use("f"), "type"), "type", "opt")),
                    ts(builder.use("t"), "not null"),
                ),
            ),
            L.each(
                L.g(n, "constraints"),
                "c",
                # Foreign keys to other tables are added separately, after the remote table is created
                L.if_(
                    L.not_(remote_elsewhere(L.g(builder.use("c"), "type"), L.g(n, "table_id"))),
                    L.if_(L.not_(L.cv("first")), ts(builder.use("t"), ",")),
                    L.cset("first", L.false()),
                    ts(builder.use("t"), "constraint"),
                    tid(builder.use("t"), L.g(builder.use("c"), "id")),
                    constraint_body(
                        builder.use("t"),
                        L.g(builder.use("c"), "type"),
                        lambda k: L.g(field_of(d, k), "id"),
                        lambda rt, k: L.g(field_of(rt, k), "id"),
                    ),
                ),
            ),
            ts(builder.use("t"), ")"),
            push_stmt(builder.use("t")),
            L.each(
                L.g(n, "indices"),
                "ix",
                builder.let("it", tok()),
                ts(builder.use("it"), "create"),
                L.if_(L.g(builder.use("ix"), "unique"), ts(builder.use("it"), "unique")),
                ts(builder.use("it"), "index"),
                tid(builder.use("it"), L.g(builder.use("ix"), "id")),
                ts(builder.use("it"), "on"),
                tid(builder.use("it"), L.g(d, "id")),
                ts(builder.use("it"), "("),
                migrate_common.comma_ids(
                    L, builder.use("it"), L.g(builder.use("ix"), "fields"), "xf", lambda k: L.g(field_of(d, k), "id")
                ),
                ts(builder.use("it"), ")"),
                push_stmt(builder.use("it")),
            ),
        ]

    L.func("table_create", ("tup", "migrate_ctx", "node_table"), None, table_create)

    # ---- field

    def field_create():
        n = L.a(1)
        d = builder.field(n, "def")
        ft = L.g(d, "type")
        return [
            builder.let("path", L.new_list("str", L.cat(builder.field(n, "table_id"), ".", L.g(d, "id")))),
            L.if_(
                L.is_tag(builder.field(ft, "type", "type", "type"), ["auto"]),
                L.m(
                    ctx("errs"),
                    "err",
                    builder.tuple(builder.use("path"), L.s("Auto (serial) fields can't be added after table creation")),
                ),
            ),
            builder.let("t", tok()),
            ts(builder.use("t"), "alter table"),
            tid(builder.use("t"), builder.field(n, "table_id")),
            ts(builder.use("t"), "add column"),
            tid(builder.use("t"), L.g(d, "id")),
            ts(builder.use("t"), L.call("to_sql_type", builder.field(ft, "type", "type", "type"))),
            L.if_(
                L.not_(builder.field(ft, "type", "opt")),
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
                                L.call(
                                    "migration_default_sql",
                                    builder.tuple(
                                        L.a(0),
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
                        L.m(ctx("errs"), "err", builder.tuple(builder.use("path"), L.s("New column missing default"))),
                    ),
                ),
            ),
            push_stmt(builder.use("t")),
            L.if_(
                L.and_(L.not_(builder.field(ft, "type", "opt")), L.is_some(builder.field(ft, "migration_default"))),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", builder.field(n, "table_id")),
                    "alter column",
                    ("id", L.g(d, "id")),
                    "drop default",
                ),
            ),
        ]

    L.func("field_create", ("tup", "migrate_ctx", "node_field"), None, field_create)

    def field_update():
        n, o = L.a(1), L.a(2)
        tbl = builder.field(n, "table_id")
        fid = L.g(builder.field(n, "def"), "id")
        t = builder.field(L.g(builder.field(n, "def"), "type"), "type")
        ot = builder.field(L.g(builder.field(o, "def"), "type"), "type")
        return [
            L.if_(
                L.not_(L.eq(fid, L.g(builder.field(o, "def"), "id"))),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "rename column",
                    ("id", L.g(builder.field(o, "def"), "id")),
                    "to",
                    ("id", fid),
                ),
            ),
            L.ifel(
                L.and_(builder.field(t, "opt"), L.not_(builder.field(ot, "opt"))),
                [
                    migrate_common.stmt(
                        L, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "drop not null"
                    )
                ],
                [
                    L.if_(
                        L.and_(L.not_(builder.field(t, "opt")), builder.field(ot, "opt")),
                        migrate_common.stmt(
                            L, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "set not null"
                        ),
                    )
                ],
            ),
            L.if_(
                L.not_(
                    L.call(
                        "prim_eq", builder.tuple(builder.field(t, "type", "type"), builder.field(ot, "type", "type"))
                    )
                ),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "alter column",
                    ("id", fid),
                    "set type",
                    ("s", L.call("to_sql_type", builder.field(t, "type", "type"))),
                ),
            ),
        ]

    L.func("field_update", ("tup", "migrate_ctx", "node_field", "node_field"), None, field_update)

    # ---- index

    L.func(
        "index_create",
        ("tup", "migrate_ctx", "node_index"),
        None,
        lambda: [
            builder.let("d", builder.field(L.a(1), "def")),
            builder.let("t", tok()),
            ts(builder.use("t"), "create"),
            L.if_(L.g(builder.use("d"), "unique"), ts(builder.use("t"), "unique")),
            ts(builder.use("t"), "index"),
            tid(builder.use("t"), L.g(builder.use("d"), "id")),
            ts(builder.use("t"), "on"),
            tid(builder.use("t"), builder.field(L.a(1), "table_id")),
            ts(builder.use("t"), "("),
            builder.let("tbl", table_of(ctx("version"), builder.field(L.a(1), "table_id"))),
            migrate_common.comma_ids(
                L,
                builder.use("t"),
                L.g(builder.use("d"), "fields"),
                "xf",
                lambda k: L.g(field_of(builder.use("tbl"), k), "id"),
            ),
            ts(builder.use("t"), ")"),
            push_stmt(builder.use("t")),
        ],
    )

    # ---- constraint

    L.func(
        "constraint_create",
        ("tup", "migrate_ctx", "node_constraint"),
        None,
        lambda: [
            builder.let("tbl", table_of(ctx("version"), builder.field(L.a(1), "table_id"))),
            builder.let("t", tok()),
            ts(builder.use("t"), "alter table"),
            tid(builder.use("t"), builder.field(L.a(1), "table_id")),
            ts(builder.use("t"), "add constraint"),
            tid(builder.use("t"), L.g(builder.field(L.a(1), "def"), "id")),
            constraint_body(
                builder.use("t"),
                L.g(builder.field(L.a(1), "def"), "type"),
                lambda k: L.g(field_of(builder.use("tbl"), k), "id"),
                lambda rt, k: L.g(field_of(rt, k), "id"),
            ),
            push_stmt(builder.use("t")),
        ],
    )

    # ---- dispatch

    L.func(
        "node_create",
        ("tup", "migrate_ctx", "node"),
        None,
        lambda: [
            L.match(
                L.a(1),
                "n",
                [
                    ("table", L.call("table_create", builder.tuple(L.a(0), builder.use("n")))),
                    ("field", L.call("field_create", builder.tuple(L.a(0), builder.use("n")))),
                    ("index", L.call("index_create", builder.tuple(L.a(0), builder.use("n")))),
                    ("constraint", L.call("constraint_create", builder.tuple(L.a(0), builder.use("n")))),
                ],
            )
        ],
    )

    def nid(x):
        return L.g(builder.field(x, "def"), "id")

    L.func(
        "node_delete",
        ("tup", "migrate_ctx", "node"),
        None,
        lambda: [
            L.match(
                L.a(1),
                "n",
                [
                    (
                        "table",
                        migrate_common.stmt(
                            L, push_stmt, "drop table", ("id", L.g(L.g(builder.use("n"), "def"), "id"))
                        ),
                    ),
                    (
                        "field",
                        migrate_common.stmt(
                            L,
                            push_stmt,
                            "alter table",
                            ("id", builder.field(builder.use("n"), "table_id")),
                            "drop column",
                            ("id", nid(builder.use("n"))),
                        ),
                    ),
                    ("index", migrate_common.stmt(L, push_stmt, "drop index", ("id", nid(builder.use("n"))))),
                    (
                        "constraint",
                        migrate_common.stmt(
                            L,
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
        return (kind, L.match(L.a(2), "o", [(kind, body)], L.panic("update across node kinds")))

    L.func(
        "node_update",
        ("tup", "migrate_ctx", "node", "node"),
        None,
        lambda: [
            L.match(
                L.a(1),
                "n",
                [
                    update_case(
                        "table",
                        L.if_(
                            L.not_(
                                L.eq(L.g(L.g(builder.use("o"), "def"), "id"), L.g(L.g(builder.use("n"), "def"), "id"))
                            ),
                            migrate_common.stmt(
                                L,
                                push_stmt,
                                "alter table",
                                ("id", L.g(L.g(builder.use("o"), "def"), "id")),
                                "rename to",
                                ("id", L.g(L.g(builder.use("n"), "def"), "id")),
                            ),
                        ),
                    ),
                    update_case(
                        "field", L.call("field_update", builder.tuple(L.a(0), builder.use("n"), builder.use("o")))
                    ),
                    update_case(
                        "index",
                        L.if_(
                            L.not_(L.eq(nid(builder.use("n")), nid(builder.use("o")))),
                            migrate_common.stmt(
                                L,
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
                        L.if_(
                            L.not_(L.eq(nid(builder.use("n")), nid(builder.use("o")))),
                            migrate_common.stmt(
                                L,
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

    L.func(
        "node_apply",
        ("tup", "migrate_ctx", ("list", "op")),
        None,
        lambda: [
            L.ifel(
                L.eq(L.len_(L.a(1)), L.int_(1)),
                [
                    L.match(
                        L.get(L.a(1), L.int_(0)),
                        "op",
                        [
                            ("create", L.call("node_create", builder.tuple(L.a(0), builder.use("op")))),
                            ("delete", L.call("node_delete", builder.tuple(L.a(0), builder.use("op")))),
                            (
                                "update",
                                L.call(
                                    "node_update",
                                    builder.tuple(
                                        L.a(0),
                                        builder.field(builder.use("op"), "new"),
                                        builder.field(builder.use("op"), "old"),
                                    ),
                                ),
                            ),
                        ],
                    )
                ],
                [
                    builder.let("parts", L.new_list("str")),
                    L.each(
                        L.a(1),
                        "op",
                        L.push(
                            builder.use("parts"),
                            L.match(
                                builder.use("op"),
                                "o",
                                [
                                    ("create", L.cat("create ", migrate_common.describe(L, builder.use("o")))),
                                    ("delete", L.cat("delete ", migrate_common.describe(L, builder.use("o")))),
                                    (
                                        "update",
                                        L.cat(
                                            "update ",
                                            migrate_common.describe(L, builder.field(builder.use("o"), "new")),
                                        ),
                                    ),
                                ],
                            ),
                        ),
                    ),
                    L.m(
                        ctx("errs"),
                        "err",
                        builder.tuple(
                            L.new_list("str"),
                            L.cat(
                                "These schema changes depend on each other and can't be ordered, split them across"
                                " versions: ",
                                L.join(builder.use("parts"), ", "),
                            ),
                        ),
                    ),
                ],
            )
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
                                            L.eq(
                                                builder.field(builder.use("x"), "remote_table"),
                                                builder.field(builder.use("y"), "remote_table"),
                                            ),
                                            L.call(
                                                "pairs_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("x"), "fields"),
                                                    builder.field(builder.use("y"), "fields"),
                                                ),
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

    def created_table(table_id):
        return builder.call_method(L.a(2), "has", gid(L, GID_TABLE, table_id))

    def cmp(tag):
        return L.var("cmp", tag)

    def same_kind(kind, body):
        return L.match(L.a(1), "o", [(kind, body)], L.panic("compare across node kinds"))

    def changed(a, b):
        return L.not_(L.eq(a, b))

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
                                    changed(
                                        L.g(L.g(builder.use("o"), "def"), "id"), L.g(L.g(builder.use("n"), "def"), "id")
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
                                L.val(
                                    builder.let(
                                        "t", builder.field(L.g(builder.field(builder.use("n"), "def"), "type"), "type")
                                    ),
                                    builder.let(
                                        "ot", builder.field(L.g(builder.field(builder.use("o"), "def"), "type"), "type")
                                    ),
                                    L.cond(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        cmp("recreate"),
                                        L.cond(
                                            L.or_(
                                                changed(
                                                    L.g(builder.field(builder.use("n"), "def"), "id"),
                                                    L.g(builder.field(builder.use("o"), "def"), "id"),
                                                ),
                                                changed(
                                                    builder.field(builder.use("n"), "table_id"),
                                                    builder.field(builder.use("o"), "table_id"),
                                                ),
                                                changed(
                                                    builder.field(builder.use("t"), "opt"),
                                                    builder.field(builder.use("ot"), "opt"),
                                                ),
                                                L.not_(
                                                    L.call(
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
                                L.cond(
                                    L.or_(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        changed(
                                            L.g(builder.field(builder.use("n"), "def"), "unique"),
                                            L.g(builder.field(builder.use("o"), "def"), "unique"),
                                        ),
                                        L.not_(
                                            strs_eq(
                                                builder.field(builder.use("n"), "fields_old_ids"),
                                                L.g(builder.field(builder.use("o"), "def"), "fields"),
                                            )
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(
                                        changed(
                                            L.g(builder.field(builder.use("n"), "def"), "id"),
                                            L.g(builder.field(builder.use("o"), "def"), "id"),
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
                                L.cond(
                                    L.or_(
                                        created_table(builder.field(builder.use("n"), "table_id")),
                                        L.not_(
                                            L.call(
                                                "ctype_eq",
                                                builder.tuple(
                                                    builder.field(builder.use("n"), "type_old_ids"),
                                                    L.g(builder.field(builder.use("o"), "def"), "type"),
                                                ),
                                            )
                                        ),
                                        L.val(
                                            L.each(
                                                builder.field(builder.use("n"), "remote_keys"),
                                                "rk",
                                                L.if_(
                                                    builder.call_method(L.a(2), "has", builder.use("rk")),
                                                    L.ret(cmp("recreate")),
                                                ),
                                            ),
                                            L.false(),
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(
                                        changed(
                                            L.g(builder.field(builder.use("n"), "def"), "id"),
                                            L.g(builder.field(builder.use("o"), "def"), "id"),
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
        return L.eq(builder.field(x, "table_id"), L.g(builder.use("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra, guard=None):
            cond = same_table(builder.use("x"))
            if guard is not None:
                cond = L.and_(cond, guard)
            return (kind, L.cond(cond, L.val(*extra, L.none("node")), L.some("node", L.a(1))))

        # Foreign keys to other tables are added (dropped) separately, after (before) the remote table is created
        # (dropped)
        own_constraint = L.not_(
            remote_elsewhere(L.g(builder.field(builder.use("x"), "def"), "type"), L.g(builder.use("root"), "table_id"))
        )
        cases = [
            absorb("field", []),
            absorb(
                "constraint",
                [L.m(builder.use("root"), "put_constraint", builder.field(builder.use("x"), "def"))] if create else [],
                own_constraint,
            ),
            absorb(
                "index",
                [L.m(builder.use("root"), "put_index", builder.field(builder.use("x"), "def"))] if create else [],
            ),
            ("table", L.some("node", L.a(1))),
        ]
        return [
            L.ret(
                L.match(
                    L.a(0),
                    "root",
                    [("table", L.match(L.a(1), "x", cases))],
                    L.some("node", L.a(1)),
                )
            )
        ]

    L.func("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    L.func("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))

    def scope(n):
        return L.cond(
            L.a(1),
            builder.field(n, "table_id"),
            L.opt_or(builder.field(n, "table_renamed_from"), "trf", builder.field(n, "table_id")),
        )

    # SqlName: Column(scope, id) "c", Constraint(scope, id) "k", Relation(id) "r", Table(id) "t"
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
                        ("table", L.new_list("str", L.cat("t", SEP, L.g(L.g(builder.use("n"), "def"), "id")))),
                        (
                            "field",
                            L.new_list(
                                "str",
                                L.cat(
                                    "c",
                                    SEP,
                                    scope(builder.use("n")),
                                    SEP,
                                    L.g(builder.field(builder.use("n"), "def"), "id"),
                                ),
                            ),
                        ),
                        (
                            "constraint",
                            L.val(
                                builder.let("cid", L.g(builder.field(builder.use("n"), "def"), "id")),
                                builder.let(
                                    "names",
                                    L.new_list(
                                        "str", L.cat("k", SEP, scope(builder.use("n")), SEP, builder.use("cid"))
                                    ),
                                ),
                                L.if_(
                                    L.is_tag(L.g(builder.field(builder.use("n"), "def"), "type"), ["primary_key"]),
                                    L.push(builder.use("names"), L.cat("r", SEP, builder.use("cid"))),
                                ),
                                builder.use("names"),
                            ),
                        ),
                        (
                            "index",
                            L.new_list("str", L.cat("r", SEP, L.g(builder.field(builder.use("n"), "def"), "id"))),
                        ),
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
                                L.g(L.g(builder.use("n"), "def"), "renamed_from"),
                                "rf",
                                [
                                    ("some", L.some("str", gid(L, GID_TABLE, builder.use("rf")))),
                                    ("none", L.none("str")),
                                ],
                            ),
                        ),
                        ("field", migrate_common.child_renamed(L, builder.use("n"), GID_FIELD)),
                        ("constraint", migrate_common.child_renamed(L, builder.use("n"), GID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(L, builder.use("n"), GID_INDEX)),
                    ],
                )
            )
        ],
    )

    # ---- migrate (the migration half of the crate's `generate`)

    L.record("migration_version", [("version", "long"), ("statements", ("list", "str"))])
    L.record(
        "migration",
        [
            ("init", ("list", "str")),
            ("get_version", "str"),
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
                L.push(
                    builder.use("versions"),
                    L.mk(
                        "migration_version",
                        entry("version", builder.use("vi")),
                        entry("statements", L.g(builder.use("state"), "statements")),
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
                                    "create table if not exists __good_version (rid int primary key, version bigint not"
                                    " null, lock int not null);"
                                ),
                                L.s(
                                    "insert into __good_version (rid, version, lock) values (0, -1, 0) on conflict do"
                                    " nothing;"
                                ),
                            ),
                        ),
                        entry("get_version", L.s("select version from __good_version where rid = 0")),
                        entry("set_version", L.s("update __good_version set version = $1")),
                        entry("versions", builder.use("versions")),
                    ),
                )
            ),
        ],
    )
