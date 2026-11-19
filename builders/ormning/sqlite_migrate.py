"""good-ormning-sqlite.atz, migration part: the node operations of `sqlite/graph/*.rs` and `migrate`, the
migration half of the crate's `generate` (good-ormning's `sqlite/mod.rs`)."""

from ..eco_mb import p
from . import migrate_common
from .common import find
from .schema_common import GID_FIELD, GID_TABLE, SEP, gid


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

    # ---- table

    def table_create():
        n = L.a(1)
        d = L.g(n, "def")
        return [
            e.let("t", tok()),
            L.m(e.v("t"), "s", L.s("create table")),
            L.m(e.v("t"), "id", L.g(d, "id")),
            L.m(e.v("t"), "s", L.s("(")),
            L.cell("first", L.true()),
            L.each(
                L.g(d, "fields"),
                "f",
                e.mb.labeled(
                    "fl",
                    e.seq(
                        L.if_(
                            L.eq(L.g(e.v("f"), "key"), L.s("rowid")),
                            L.if_(L.eq(L.g(e.v("f"), "id"), L.s("rowid")), e.mb.return_label("fl")),
                            L.if_(L.not_(L.cv("first")), L.m(e.v("t"), "s", L.s(","))),
                            L.cset("first", L.false()),
                            L.m(e.v("t"), "id", L.g(e.v("f"), "id")),
                            L.m(e.v("t"), "s", L.s("integer primary key")),
                            e.mb.return_label("fl"),
                        ),
                        L.if_(L.not_(L.cv("first")), L.m(e.v("t"), "s", L.s(","))),
                        L.cset("first", L.false()),
                        L.m(e.v("t"), "id", L.g(e.v("f"), "id")),
                        L.m(e.v("t"), "s", L.call("to_sql_type", e.fld(L.g(e.v("f"), "type"), "type", "type", "type"))),
                        L.if_(L.not_(e.fld(L.g(e.v("f"), "type"), "type", "opt")), L.m(e.v("t"), "s", L.s("not null"))),
                    ),
                ),
            ),
            e.let(
                "rowid_alias",
                L.match(
                    find(L, L.g(d, "fields"), lambda f: L.g(f, "key"), L.s("rowid"), "field"),
                    "rf",
                    [("some", L.not_(L.eq(L.g(e.v("rf"), "id"), L.s("rowid")))), ("none", L.false())],
                ),
            ),
            L.each(
                L.g(n, "constraints"),
                "c",
                e.mb.labeled(
                    "cl",
                    e.seq(
                        e.match_of(
                            L.g(e.v("c"), "type"),
                            "pk",
                            e.seq(),
                            (
                                "primary_key",
                                L.if_(
                                    L.and_(
                                        L.eq(L.len_(e.fld(e.v("pk"), "fields")), L.int_(1)),
                                        L.eq(L.get(e.fld(e.v("pk"), "fields"), L.int_(0)), L.s("rowid")),
                                        e.v("rowid_alias"),
                                    ),
                                    e.mb.return_label("cl"),
                                ),
                            ),
                        ),
                        L.if_(L.not_(L.cv("first")), L.m(e.v("t"), "s", L.s(","))),
                        L.cset("first", L.false()),
                        e.match_of(
                            L.g(e.v("c"), "type"),
                            "ct",
                            None,
                            (
                                "primary_key",
                                e.seq(
                                    L.m(e.v("t"), "s", L.s("primary key (")),
                                    migrate_common.comma_ids(
                                        L,
                                        e.v("t"),
                                        e.fld(e.v("ct"), "fields"),
                                        "pf",
                                        lambda k: L.g(field_of(d, k), "id"),
                                    ),
                                    L.m(e.v("t"), "s", L.s(")")),
                                ),
                            ),
                            (
                                "foreign_key",
                                e.seq(
                                    L.m(e.v("t"), "s", L.s("foreign key (")),
                                    migrate_common.comma_ids(
                                        L,
                                        e.v("t"),
                                        e.fld(e.v("ct"), "fields"),
                                        "lf",
                                        lambda pr: L.g(field_of(d, L.at(pr, 0)), "id"),
                                    ),
                                    L.m(e.v("t"), "s", L.s(") references")),
                                    L.m(
                                        e.v("t"),
                                        "id",
                                        e.call_m(ctx("table_sql_names"), "get", e.fld(e.v("ct"), "remote_table")),
                                    ),
                                    L.m(e.v("t"), "s", L.s("(")),
                                    e.let("remote", table_of(ctx("version"), e.fld(e.v("ct"), "remote_table"))),
                                    migrate_common.comma_ids(
                                        L,
                                        e.v("t"),
                                        e.fld(e.v("ct"), "fields"),
                                        "rf2",
                                        lambda pr: L.g(field_of(e.v("remote"), L.at(pr, 1)), "id"),
                                    ),
                                    L.m(e.v("t"), "s", L.s(")")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.m(e.v("t"), "s", L.s(")")),
            push_stmt(e.v("t")),
            L.each(
                L.g(n, "indices"),
                "ix",
                e.let("it", tok()),
                L.m(e.v("it"), "s", L.s("create")),
                L.if_(L.g(e.v("ix"), "unique"), L.m(e.v("it"), "s", L.s("unique"))),
                L.m(e.v("it"), "s", L.s("index")),
                L.m(e.v("it"), "id", L.g(e.v("ix"), "id")),
                L.m(e.v("it"), "s", L.s("on")),
                L.m(e.v("it"), "id", L.g(d, "id")),
                L.m(e.v("it"), "s", L.s("(")),
                migrate_common.comma_ids(
                    L, e.v("it"), L.g(e.v("ix"), "fields"), "xf", lambda k: L.g(field_of(d, k), "id")
                ),
                L.m(e.v("it"), "s", L.s(")")),
                push_stmt(e.v("it")),
            ),
        ]

    L.func("table_create", ("tup", "migrate_ctx", "node_table"), None, table_create)

    # ---- field

    def field_path():
        return L.new_list("str", L.cat(e.fld(L.a(1), "table_id"), ".", L.g(e.fld(L.a(1), "def"), "id")))

    def field_create():
        n = L.a(1)
        d = e.fld(n, "def")
        ft = L.g(d, "type")
        return [
            e.let("path", field_path()),
            L.if_(
                L.is_tag(e.fld(ft, "type", "type", "type"), ["auto"]),
                L.m(
                    ctx("errs"),
                    "err",
                    e.tup(e.v("path"), L.s("Auto (serial) fields can't be added after table creation")),
                ),
            ),
            e.let("t", tok()),
            L.m(e.v("t"), "s", L.s("alter table")),
            L.m(e.v("t"), "id", e.fld(n, "table_id")),
            L.m(e.v("t"), "s", L.s("add column")),
            L.m(e.v("t"), "id", L.g(d, "id")),
            L.m(e.v("t"), "s", L.call("to_sql_type", e.fld(ft, "type", "type", "type"))),
            L.if_(
                L.not_(e.fld(ft, "type", "opt")),
                e.match_of(
                    e.fld(ft, "migration_default"),
                    "dflt",
                    None,
                    (
                        "some",
                        e.seq(
                            L.m(e.v("t"), "s", L.s("not null default")),
                            L.m(e.v("t"), "s", L.s("(")),
                            L.m(
                                e.v("t"),
                                "s",
                                L.call(
                                    "migration_default_sql",
                                    e.tup(L.a(0), e.v("path"), e.fld(n, "table_id"), d, e.v("dflt")),
                                ),
                            ),
                            L.m(e.v("t"), "s", L.s(")")),
                        ),
                    ),
                    ("none", L.m(ctx("errs"), "err", e.tup(e.v("path"), L.s("New column missing default")))),
                ),
            ),
            push_stmt(e.v("t")),
        ]

    L.func("field_create", ("tup", "migrate_ctx", "node_field"), None, field_create)

    # ---- index

    L.func(
        "index_create",
        ("tup", "migrate_ctx", "node_index"),
        None,
        lambda: [
            e.let("d", e.fld(L.a(1), "def")),
            e.let("t", tok()),
            L.m(e.v("t"), "s", L.s("create")),
            L.if_(L.g(e.v("d"), "unique"), L.m(e.v("t"), "s", L.s("unique"))),
            L.m(e.v("t"), "s", L.s("index")),
            L.m(e.v("t"), "id", L.g(e.v("d"), "id")),
            L.m(e.v("t"), "s", L.s("on")),
            L.m(e.v("t"), "id", e.fld(L.a(1), "table_id")),
            L.m(e.v("t"), "s", L.s("(")),
            e.let("tbl", table_of(ctx("version"), e.fld(L.a(1), "table_id"))),
            migrate_common.comma_ids(
                L, e.v("t"), L.g(e.v("d"), "fields"), "xf", lambda k: L.g(field_of(e.v("tbl"), k), "id")
            ),
            L.m(e.v("t"), "s", L.s(")")),
            push_stmt(e.v("t")),
        ],
    )

    # ---- dispatch

    def constraint_err(verb):
        return L.m(
            ctx("errs"),
            "err",
            e.tup(
                L.new_list("str", L.cat(e.fld(e.v("n"), "table_id"), ".", L.g(e.fld(e.v("n"), "def"), "id"))),
                L.s(
                    "Sqlite can't "
                    + verb
                    + " or change constraints on an existing table. Instead create a new table with the desired"
                    " constraints, copy the data over in the `migrate` callback, then drop the old table in a later"
                    " version."
                ),
            ),
        )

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
                    ("constraint", constraint_err("add")),
                ],
            )
        ],
    )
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
                        L.if_(
                            L.not_(L.eq(L.g(e.fld(e.v("n"), "def"), "id"), L.s("rowid"))),
                            migrate_common.stmt(
                                L,
                                push_stmt,
                                "alter table",
                                ("id", e.fld(e.v("n"), "table_id")),
                                "drop column",
                                ("id", L.g(e.fld(e.v("n"), "def"), "id")),
                            ),
                        ),
                    ),
                    (
                        "index",
                        migrate_common.stmt(L, push_stmt, "drop index", ("id", L.g(e.fld(e.v("n"), "def"), "id"))),
                    ),
                    ("constraint", constraint_err("remove")),
                ],
            )
        ],
    )
    L.func(
        "node_update",
        ("tup", "migrate_ctx", "node", "node"),
        None,
        lambda: [
            L.match(
                L.a(1),
                "n",
                [
                    (
                        "table",
                        L.match(
                            L.a(2),
                            "o",
                            [
                                (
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
                                )
                            ],
                            L.panic("update across node kinds"),
                        ),
                    ),
                    (
                        "field",
                        L.match(
                            L.a(2),
                            "o",
                            [
                                (
                                    "field",
                                    L.if_(
                                        L.not_(
                                            L.eq(L.g(e.fld(e.v("n"), "def"), "id"), L.g(e.fld(e.v("o"), "def"), "id"))
                                        ),
                                        migrate_common.stmt(
                                            L,
                                            push_stmt,
                                            "alter table",
                                            ("id", e.fld(e.v("n"), "table_id")),
                                            "rename column",
                                            ("id", L.g(e.fld(e.v("o"), "def"), "id")),
                                            "to",
                                            ("id", L.g(e.fld(e.v("n"), "def"), "id")),
                                        ),
                                    ),
                                )
                            ],
                            L.panic("update across node kinds"),
                        ),
                    ),
                    ("index", L.if_(L.not_(L.is_tag(L.a(2), ["index"])), L.panic("update across node kinds"))),
                    (
                        "constraint",
                        L.if_(L.not_(L.is_tag(L.a(2), ["constraint"])), L.panic("update across node kinds")),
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
                                    L.not_(L.eq(L.g(L.g(e.v("o"), "def"), "id"), L.g(L.g(e.v("n"), "def"), "id"))),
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
                                                L.not_(L.eq(e.fld(e.v("t"), "opt"), e.fld(e.v("ot"), "opt"))),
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
                                            cmp("recreate"),
                                            L.cond(
                                                L.or_(
                                                    L.not_(
                                                        L.eq(
                                                            L.g(e.fld(e.v("n"), "def"), "id"),
                                                            L.g(e.fld(e.v("o"), "def"), "id"),
                                                        )
                                                    ),
                                                    L.not_(
                                                        L.eq(e.fld(e.v("n"), "table_id"), e.fld(e.v("o"), "table_id"))
                                                    ),
                                                ),
                                                cmp("update"),
                                                cmp("do_nothing"),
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
                                L.cond(
                                    L.or_(
                                        created_table(e.fld(e.v("n"), "table_id")),
                                        L.not_(
                                            L.eq(L.g(e.fld(e.v("n"), "def"), "id"), L.g(e.fld(e.v("o"), "def"), "id"))
                                        ),
                                        L.not_(
                                            L.eq(
                                                L.g(e.fld(e.v("n"), "def"), "unique"),
                                                L.g(e.fld(e.v("o"), "def"), "unique"),
                                            )
                                        ),
                                        L.not_(
                                            strs_eq(
                                                e.fld(e.v("n"), "fields_old_ids"), L.g(e.fld(e.v("o"), "def"), "fields")
                                            )
                                        ),
                                    ),
                                    cmp("recreate"),
                                    cmp("do_nothing"),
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
                                    ),
                                    cmp("recreate"),
                                    cmp("do_nothing"),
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
        def absorb(kind, extra):
            return (
                kind,
                L.cond(same_table(e.v("x")), L.val(*extra, L.none("node")), L.some("node", L.a(1))),
            )

        cases = [
            absorb("field", []),
            absorb("constraint", [L.m(e.v("root"), "put_constraint", e.fld(e.v("x"), "def"))] if create else []),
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
                            L.new_list(
                                "str",
                                L.cat(
                                    "c",
                                    SEP,
                                    L.cond(
                                        L.a(1),
                                        e.fld(e.v("n"), "table_id"),
                                        L.opt_or(
                                            e.fld(e.v("n"), "table_renamed_from"), "trf", e.fld(e.v("n"), "table_id")
                                        ),
                                    ),
                                    SEP,
                                    L.g(e.fld(e.v("n"), "def"), "id"),
                                ),
                            ),
                        ),
                        ("constraint", L.new_list("str")),
                        ("index", L.new_list("str", L.cat("i", SEP, L.g(e.fld(e.v("n"), "def"), "id")))),
                    ],
                )
            )
        ],
    )

    from .schema_common import GID_CONSTRAINT, GID_INDEX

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
                        p("set_version", L.s("update __good_version set version = ?")),
                        p("versions", e.v("versions")),
                    ),
                )
            ),
        ],
    )
