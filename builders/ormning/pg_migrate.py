"""good-ormning-pg.atz, migration part: the node operations of `pg/graph/*.rs` and `migrate`, the migration half of
the crate's `generate` (good-ormning's `pg/mod.rs`)."""

from ..eco_mb import p
from . import migrate_common
from .common import find
from .schema_common import GID_CONSTRAINT, GID_FIELD, GID_INDEX, GID_TABLE, SEP, gid


def declare(L):
    e = L.e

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
        return e.match_of(
            ctype,
            "ct",
            None,
            (
                "primary_key",
                e.seq(
                    ts(t, "primary key ("),
                    migrate_common.comma_ids(L, t, e.fld(e.v("ct"), "fields"), "pf", local_of),
                    ts(t, ")"),
                ),
            ),
            (
                "foreign_key",
                e.seq(
                    ts(t, "foreign key ("),
                    migrate_common.comma_ids(L, t, e.fld(e.v("ct"), "fields"), "lf", lambda pr: local_of(L.at(pr, 0))),
                    ts(t, ") references"),
                    tid(t, e.call_m(ctx("table_sql_names"), "get", e.fld(e.v("ct"), "remote_table"))),
                    ts(t, "("),
                    e.let("remote", table_of(ctx("version"), e.fld(e.v("ct"), "remote_table"))),
                    migrate_common.comma_ids(
                        L, t, e.fld(e.v("ct"), "fields"), "rf", lambda pr: remote_of(e.v("remote"), L.at(pr, 1))
                    ),
                    ts(t, ")"),
                ),
            ),
        )

    def remote_elsewhere(ctype, table_id):
        """Whether the constraint type is a foreign key to a table other than `table_id`."""
        return L.match(
            ctype, "rx", [("foreign_key", L.not_(L.eq(e.fld(e.v("rx"), "remote_table"), table_id)))], L.false()
        )

    # ---- table

    def table_create():
        n = L.a(1)
        d = L.g(n, "def")
        return [
            e.let("t", tok()),
            ts(e.v("t"), "create table"),
            tid(e.v("t"), L.g(d, "id")),
            ts(e.v("t"), "("),
            L.cell("first", L.true()),
            L.each(
                L.g(d, "fields"),
                "f",
                L.if_(L.not_(L.cv("first")), ts(e.v("t"), ",")),
                L.cset("first", L.false()),
                tid(e.v("t"), L.g(e.v("f"), "id")),
                ts(e.v("t"), L.call("to_sql_type", e.fld(L.g(e.v("f"), "type"), "type", "type", "type"))),
                L.if_(L.not_(e.fld(L.g(e.v("f"), "type"), "type", "opt")), ts(e.v("t"), "not null")),
            ),
            L.each(
                L.g(n, "constraints"),
                "c",
                # Foreign keys to other tables are added separately, after the remote table is created
                L.if_(
                    L.not_(remote_elsewhere(L.g(e.v("c"), "type"), L.g(n, "table_id"))),
                    L.if_(L.not_(L.cv("first")), ts(e.v("t"), ",")),
                    L.cset("first", L.false()),
                    ts(e.v("t"), "constraint"),
                    tid(e.v("t"), L.g(e.v("c"), "id")),
                    constraint_body(
                        e.v("t"),
                        L.g(e.v("c"), "type"),
                        lambda k: L.g(field_of(d, k), "id"),
                        lambda rt, k: L.g(field_of(rt, k), "id"),
                    ),
                ),
            ),
            ts(e.v("t"), ")"),
            push_stmt(e.v("t")),
            L.each(
                L.g(n, "indices"),
                "ix",
                e.let("it", tok()),
                ts(e.v("it"), "create"),
                L.if_(L.g(e.v("ix"), "unique"), ts(e.v("it"), "unique")),
                ts(e.v("it"), "index"),
                tid(e.v("it"), L.g(e.v("ix"), "id")),
                ts(e.v("it"), "on"),
                tid(e.v("it"), L.g(d, "id")),
                ts(e.v("it"), "("),
                migrate_common.comma_ids(
                    L, e.v("it"), L.g(e.v("ix"), "fields"), "xf", lambda k: L.g(field_of(d, k), "id")
                ),
                ts(e.v("it"), ")"),
                push_stmt(e.v("it")),
            ),
        ]

    L.func("table_create", ("tup", "migrate_ctx", "node_table"), None, table_create)

    # ---- field

    def field_create():
        n = L.a(1)
        d = e.fld(n, "def")
        ft = L.g(d, "type")
        return [
            e.let("path", L.new_list("str", L.cat(e.fld(n, "table_id"), ".", L.g(d, "id")))),
            L.if_(
                L.is_tag(e.fld(ft, "type", "type", "type"), ["auto"]),
                L.m(
                    ctx("errs"),
                    "err",
                    e.tup(e.v("path"), L.s("Auto (serial) fields can't be added after table creation")),
                ),
            ),
            e.let("t", tok()),
            ts(e.v("t"), "alter table"),
            tid(e.v("t"), e.fld(n, "table_id")),
            ts(e.v("t"), "add column"),
            tid(e.v("t"), L.g(d, "id")),
            ts(e.v("t"), L.call("to_sql_type", e.fld(ft, "type", "type", "type"))),
            L.if_(
                L.not_(e.fld(ft, "type", "opt")),
                e.match_of(
                    e.fld(ft, "migration_default"),
                    "dflt",
                    None,
                    (
                        "some",
                        e.seq(
                            ts(e.v("t"), "not null default"),
                            ts(
                                e.v("t"),
                                L.call(
                                    "migration_default_sql",
                                    e.tup(L.a(0), e.v("path"), e.fld(n, "table_id"), d, e.v("dflt")),
                                ),
                            ),
                        ),
                    ),
                    ("none", L.m(ctx("errs"), "err", e.tup(e.v("path"), L.s("New column missing default")))),
                ),
            ),
            push_stmt(e.v("t")),
            L.if_(
                L.and_(L.not_(e.fld(ft, "type", "opt")), L.is_some(e.fld(ft, "migration_default"))),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", e.fld(n, "table_id")),
                    "alter column",
                    ("id", L.g(d, "id")),
                    "drop default",
                ),
            ),
        ]

    L.func("field_create", ("tup", "migrate_ctx", "node_field"), None, field_create)

    def field_update():
        n, o = L.a(1), L.a(2)
        tbl = e.fld(n, "table_id")
        fid = L.g(e.fld(n, "def"), "id")
        t = e.fld(L.g(e.fld(n, "def"), "type"), "type")
        ot = e.fld(L.g(e.fld(o, "def"), "type"), "type")
        return [
            L.if_(
                L.not_(L.eq(fid, L.g(e.fld(o, "def"), "id"))),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "rename column",
                    ("id", L.g(e.fld(o, "def"), "id")),
                    "to",
                    ("id", fid),
                ),
            ),
            L.ifel(
                L.and_(e.fld(t, "opt"), L.not_(e.fld(ot, "opt"))),
                [
                    migrate_common.stmt(
                        L, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "drop not null"
                    )
                ],
                [
                    L.if_(
                        L.and_(L.not_(e.fld(t, "opt")), e.fld(ot, "opt")),
                        migrate_common.stmt(
                            L, push_stmt, "alter table", ("id", tbl), "alter column", ("id", fid), "set not null"
                        ),
                    )
                ],
            ),
            L.if_(
                L.not_(L.call("prim_eq", e.tup(e.fld(t, "type", "type"), e.fld(ot, "type", "type")))),
                migrate_common.stmt(
                    L,
                    push_stmt,
                    "alter table",
                    ("id", tbl),
                    "alter column",
                    ("id", fid),
                    "set type",
                    ("s", L.call("to_sql_type", e.fld(t, "type", "type"))),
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
            e.let("d", e.fld(L.a(1), "def")),
            e.let("t", tok()),
            ts(e.v("t"), "create"),
            L.if_(L.g(e.v("d"), "unique"), ts(e.v("t"), "unique")),
            ts(e.v("t"), "index"),
            tid(e.v("t"), L.g(e.v("d"), "id")),
            ts(e.v("t"), "on"),
            tid(e.v("t"), e.fld(L.a(1), "table_id")),
            ts(e.v("t"), "("),
            e.let("tbl", table_of(ctx("version"), e.fld(L.a(1), "table_id"))),
            migrate_common.comma_ids(
                L, e.v("t"), L.g(e.v("d"), "fields"), "xf", lambda k: L.g(field_of(e.v("tbl"), k), "id")
            ),
            ts(e.v("t"), ")"),
            push_stmt(e.v("t")),
        ],
    )

    # ---- constraint

    L.func(
        "constraint_create",
        ("tup", "migrate_ctx", "node_constraint"),
        None,
        lambda: [
            e.let("tbl", table_of(ctx("version"), e.fld(L.a(1), "table_id"))),
            e.let("t", tok()),
            ts(e.v("t"), "alter table"),
            tid(e.v("t"), e.fld(L.a(1), "table_id")),
            ts(e.v("t"), "add constraint"),
            tid(e.v("t"), L.g(e.fld(L.a(1), "def"), "id")),
            constraint_body(
                e.v("t"),
                L.g(e.fld(L.a(1), "def"), "type"),
                lambda k: L.g(field_of(e.v("tbl"), k), "id"),
                lambda rt, k: L.g(field_of(rt, k), "id"),
            ),
            push_stmt(e.v("t")),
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
                    ("table", L.call("table_create", e.tup(L.a(0), e.v("n")))),
                    ("field", L.call("field_create", e.tup(L.a(0), e.v("n")))),
                    ("index", L.call("index_create", e.tup(L.a(0), e.v("n")))),
                    ("constraint", L.call("constraint_create", e.tup(L.a(0), e.v("n")))),
                ],
            )
        ],
    )

    def nid(x):
        return L.g(e.fld(x, "def"), "id")

    L.func(
        "node_delete",
        ("tup", "migrate_ctx", "node"),
        None,
        lambda: [
            L.match(
                L.a(1),
                "n",
                [
                    ("table", migrate_common.stmt(L, push_stmt, "drop table", ("id", L.g(L.g(e.v("n"), "def"), "id")))),
                    (
                        "field",
                        migrate_common.stmt(
                            L,
                            push_stmt,
                            "alter table",
                            ("id", e.fld(e.v("n"), "table_id")),
                            "drop column",
                            ("id", nid(e.v("n"))),
                        ),
                    ),
                    ("index", migrate_common.stmt(L, push_stmt, "drop index", ("id", nid(e.v("n"))))),
                    (
                        "constraint",
                        migrate_common.stmt(
                            L,
                            push_stmt,
                            "alter table",
                            ("id", e.fld(e.v("n"), "table_id")),
                            "drop constraint",
                            ("id", nid(e.v("n"))),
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
                            L.not_(L.eq(L.g(L.g(e.v("o"), "def"), "id"), L.g(L.g(e.v("n"), "def"), "id"))),
                            migrate_common.stmt(
                                L,
                                push_stmt,
                                "alter table",
                                ("id", L.g(L.g(e.v("o"), "def"), "id")),
                                "rename to",
                                ("id", L.g(L.g(e.v("n"), "def"), "id")),
                            ),
                        ),
                    ),
                    update_case("field", L.call("field_update", e.tup(L.a(0), e.v("n"), e.v("o")))),
                    update_case(
                        "index",
                        L.if_(
                            L.not_(L.eq(nid(e.v("n")), nid(e.v("o")))),
                            migrate_common.stmt(
                                L, push_stmt, "alter index", ("id", nid(e.v("o"))), "rename to", ("id", nid(e.v("n")))
                            ),
                        ),
                    ),
                    update_case(
                        "constraint",
                        L.if_(
                            L.not_(L.eq(nid(e.v("n")), nid(e.v("o")))),
                            migrate_common.stmt(
                                L,
                                push_stmt,
                                "alter table",
                                ("id", e.fld(e.v("n"), "table_id")),
                                "rename constraint",
                                ("id", nid(e.v("o"))),
                                "to",
                                ("id", nid(e.v("n"))),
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
                            ("create", L.call("node_create", e.tup(L.a(0), e.v("op")))),
                            ("delete", L.call("node_delete", e.tup(L.a(0), e.v("op")))),
                            (
                                "update",
                                L.call("node_update", e.tup(L.a(0), e.fld(e.v("op"), "new"), e.fld(e.v("op"), "old"))),
                            ),
                        ],
                    )
                ],
                [
                    e.let("parts", L.new_list("str")),
                    L.each(
                        L.a(1),
                        "op",
                        L.push(
                            e.v("parts"),
                            L.match(
                                e.v("op"),
                                "o",
                                [
                                    ("create", L.cat("create ", migrate_common.describe(L, e.v("o")))),
                                    ("delete", L.cat("delete ", migrate_common.describe(L, e.v("o")))),
                                    ("update", L.cat("update ", migrate_common.describe(L, e.fld(e.v("o"), "new")))),
                                ],
                            ),
                        ),
                    ),
                    L.m(
                        ctx("errs"),
                        "err",
                        e.tup(
                            L.new_list("str"),
                            L.cat(
                                "These schema changes depend on each other and can't be ordered, split them across"
                                " versions: ",
                                L.join(e.v("parts"), ", "),
                            ),
                        ),
                    ),
                ],
            )
        ],
    )

    # ---- comparisons

    def strs_eq(a, b):
        return L.call("strs_eq", e.tup(a, b))

    L.func(
        "strs_eq",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            L.if_(L.not_(L.eq(L.len_(L.a(0)), L.len_(L.a(1)))), L.ret(L.false())),
            L.range_(
                L.len_(L.a(0)),
                "i",
                L.if_(L.not_(L.eq(L.get(L.a(0), e.v("i")), L.get(L.a(1), e.v("i")))), L.ret(L.false())),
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
                e.let("x", L.get(L.a(0), e.v("i"))),
                e.let("y", L.get(L.a(1), e.v("i"))),
                L.if_(
                    L.not_(
                        L.and_(L.eq(L.at(e.v("x"), 0), L.at(e.v("y"), 0)), L.eq(L.at(e.v("x"), 1), L.at(e.v("y"), 1)))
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
                                [("primary_key", strs_eq(e.fld(e.v("x"), "fields"), e.fld(e.v("y"), "fields")))],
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
                                            L.eq(e.fld(e.v("x"), "remote_table"), e.fld(e.v("y"), "remote_table")),
                                            L.call(
                                                "pairs_eq", e.tup(e.fld(e.v("x"), "fields"), e.fld(e.v("y"), "fields"))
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
        return e.call_m(L.a(2), "has", gid(L, GID_TABLE, table_id))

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
                                    changed(L.g(L.g(e.v("o"), "def"), "id"), L.g(L.g(e.v("n"), "def"), "id")),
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
                                    e.let("t", e.fld(L.g(e.fld(e.v("n"), "def"), "type"), "type")),
                                    e.let("ot", e.fld(L.g(e.fld(e.v("o"), "def"), "type"), "type")),
                                    L.cond(
                                        created_table(e.fld(e.v("n"), "table_id")),
                                        cmp("recreate"),
                                        L.cond(
                                            L.or_(
                                                changed(
                                                    L.g(e.fld(e.v("n"), "def"), "id"), L.g(e.fld(e.v("o"), "def"), "id")
                                                ),
                                                changed(e.fld(e.v("n"), "table_id"), e.fld(e.v("o"), "table_id")),
                                                changed(e.fld(e.v("t"), "opt"), e.fld(e.v("ot"), "opt")),
                                                L.not_(
                                                    L.call(
                                                        "prim_eq",
                                                        e.tup(
                                                            e.fld(e.v("t"), "type", "type"),
                                                            e.fld(e.v("ot"), "type", "type"),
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
                                        created_table(e.fld(e.v("n"), "table_id")),
                                        changed(
                                            L.g(e.fld(e.v("n"), "def"), "unique"), L.g(e.fld(e.v("o"), "def"), "unique")
                                        ),
                                        L.not_(
                                            strs_eq(
                                                e.fld(e.v("n"), "fields_old_ids"), L.g(e.fld(e.v("o"), "def"), "fields")
                                            )
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(
                                        changed(L.g(e.fld(e.v("n"), "def"), "id"), L.g(e.fld(e.v("o"), "def"), "id")),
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
                                        created_table(e.fld(e.v("n"), "table_id")),
                                        L.not_(
                                            L.call(
                                                "ctype_eq",
                                                e.tup(
                                                    e.fld(e.v("n"), "type_old_ids"), L.g(e.fld(e.v("o"), "def"), "type")
                                                ),
                                            )
                                        ),
                                        L.val(
                                            L.each(
                                                e.fld(e.v("n"), "remote_keys"),
                                                "rk",
                                                L.if_(e.call_m(L.a(2), "has", e.v("rk")), L.ret(cmp("recreate"))),
                                            ),
                                            L.false(),
                                        ),
                                    ),
                                    cmp("recreate"),
                                    L.cond(
                                        changed(L.g(e.fld(e.v("n"), "def"), "id"), L.g(e.fld(e.v("o"), "def"), "id")),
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
        return L.eq(e.fld(x, "table_id"), L.g(e.v("root"), "table_id"))

    def coalesce(create):
        def absorb(kind, extra, guard=None):
            cond = same_table(e.v("x"))
            if guard is not None:
                cond = L.and_(cond, guard)
            return (kind, L.cond(cond, L.val(*extra, L.none("node")), L.some("node", L.a(1))))

        # Foreign keys to other tables are added (dropped) separately, after (before) the remote table is created
        # (dropped)
        own_constraint = L.not_(remote_elsewhere(L.g(e.fld(e.v("x"), "def"), "type"), L.g(e.v("root"), "table_id")))
        cases = [
            absorb("field", []),
            absorb(
                "constraint",
                [L.m(e.v("root"), "put_constraint", e.fld(e.v("x"), "def"))] if create else [],
                own_constraint,
            ),
            absorb("index", [L.m(e.v("root"), "put_index", e.fld(e.v("x"), "def"))] if create else []),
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
            L.a(1), e.fld(n, "table_id"), L.opt_or(e.fld(n, "table_renamed_from"), "trf", e.fld(n, "table_id"))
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
                        ("table", L.new_list("str", L.cat("t", SEP, L.g(L.g(e.v("n"), "def"), "id")))),
                        (
                            "field",
                            L.new_list("str", L.cat("c", SEP, scope(e.v("n")), SEP, L.g(e.fld(e.v("n"), "def"), "id"))),
                        ),
                        (
                            "constraint",
                            L.val(
                                e.let("cid", L.g(e.fld(e.v("n"), "def"), "id")),
                                e.let("names", L.new_list("str", L.cat("k", SEP, scope(e.v("n")), SEP, e.v("cid")))),
                                L.if_(
                                    L.is_tag(L.g(e.fld(e.v("n"), "def"), "type"), ["primary_key"]),
                                    L.push(e.v("names"), L.cat("r", SEP, e.v("cid"))),
                                ),
                                e.v("names"),
                            ),
                        ),
                        ("index", L.new_list("str", L.cat("r", SEP, L.g(e.fld(e.v("n"), "def"), "id")))),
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
                    e.v("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.match(
                                L.g(L.g(e.v("n"), "def"), "renamed_from"),
                                "rf",
                                [("some", L.some("str", gid(L, GID_TABLE, e.v("rf")))), ("none", L.none("str"))],
                            ),
                        ),
                        ("field", migrate_common.child_renamed(L, e.v("n"), GID_FIELD)),
                        ("constraint", migrate_common.child_renamed(L, e.v("n"), GID_CONSTRAINT)),
                        ("index", migrate_common.child_renamed(L, e.v("n"), GID_INDEX)),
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
            ("lock", "str"),
            ("unlock", "str"),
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
            L.if_(L.eq(L.len_(e.v("arg")), L.int_(0)), L.ret(err_one(L.s("No versions provided")))),
            e.let("seen", L.new_list("long")),
            L.each(
                e.v("arg"),
                "pv",
                L.each(
                    e.v("seen"),
                    "sv",
                    L.if_(
                        L.eq(e.v("sv"), L.at(e.v("pv"), 0)),
                        L.ret(err_one(L.cat("Version ", L.to_s(L.at(e.v("pv"), 0)), " was provided multiple times"))),
                    ),
                ),
                L.push(e.v("seen"), L.at(e.v("pv"), 0)),
                L.if_(
                    L.not_(L.g(L.at(e.v("pv"), 1), "built")),
                    L.panic("Version ", L.to_s(L.at(e.v("pv"), 0)), " was not built"),
                ),
            ),
            e.let("errs", L.call("errs_new")),
            e.let("versions", L.new_list("migration_version")),
            L.cell("prev", L.none("version")),
            L.cell("prev_i", L.none("long")),
            L.each(
                e.v("arg"),
                "pv",
                e.let("vi", L.at(e.v("pv"), 0)),
                e.let("version", L.at(e.v("pv"), 1)),
                e.let("path", L.new_list("str", L.cat("Migration to ", L.to_s(e.v("vi"))))),
                e.match_of(
                    L.cv("prev_i"),
                    "pi",
                    e.seq(),
                    (
                        "some",
                        L.if_(
                            L.not_(L.eq(e.v("vi"), L.add(e.v("pi"), L.long(1)))),
                            L.m(
                                e.v("errs"),
                                "err",
                                e.tup(
                                    e.v("path"),
                                    L.cat(
                                        "Version numbers are not consecutive (",
                                        L.to_s(e.v("pi")),
                                        " to ",
                                        L.to_s(e.v("vi")),
                                        ") - was an intermediate version deleted?",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.let("names", L.new_map("str", "str")),
                L.each(
                    L.g(e.v("version"), "tables"),
                    "t",
                    e.call_m(e.v("names"), "put", e.tup(L.g(e.v("t"), "id"), L.g(e.v("t"), "id"))),
                ),
                e.let(
                    "state",
                    L.new(
                        "migrate_ctx",
                        p("errs", e.v("errs")),
                        p("statements", L.new_list("str")),
                        p("table_sql_names", e.v("names")),
                        p("version", e.v("version")),
                    ),
                ),
                e.let("current", L.call("to_migrate_nodes", e.v("version"))),
                e.let(
                    "prev_nodes",
                    L.match(
                        L.cv("prev"),
                        "pvv",
                        [
                            ("some", L.some(("list", "gentry"), L.call("to_migrate_nodes", e.v("pvv")))),
                            ("none", L.none(("list", "gentry"))),
                        ],
                    ),
                ),
                L.call("migrate_graph", e.tup(e.v("state"), e.v("prev_nodes"), e.v("current"))),
                L.push(
                    e.v("versions"),
                    L.mk(
                        "migration_version", p("version", e.v("vi")), p("statements", L.g(e.v("state"), "statements"))
                    ),
                ),
                L.cset("prev", L.some("version", e.v("version"))),
                L.cset("prev_i", L.some("long", e.v("vi"))),
            ),
            L.if_(
                L.lt(L.int_(0), L.len_(L.g(e.v("errs"), "messages"))),
                L.ret(L.var("migration_res", "err", L.g(e.v("errs"), "messages"))),
            ),
            L.ret(
                L.var(
                    "migration_res",
                    "ok",
                    L.mk(
                        "migration",
                        p(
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
                        p("get_version", L.s("select version from __good_version where rid = 0")),
                        p("set_version", L.s("update __good_version set version = $1")),
                        p(
                            "lock",
                            L.s("update __good_version set lock = 1 where rid = 0 and lock = 0 returning version"),
                        ),
                        p("unlock", L.s("update __good_version set lock = 0")),
                        p("versions", e.v("versions")),
                    ),
                )
            ),
        ],
    )
