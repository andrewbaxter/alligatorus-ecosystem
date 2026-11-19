"""good-ormning-mariadb.atz, migration part: the node operations of `mariadb/graph/*.rs` and `migrate`, the migration
half of the crate's `generate` (good-ormning's `mariadb/mod.rs`: the per-version field/key checks, the graph
migration, the statement hash that lets an interrupted migration resume, the version table SQL)."""

from ..eco_mb import p
from . import migrate_common
from .common import contains, find, sorted_put
from .mariadb_schema import TEMPORAL
from .schema_common import GID_CONSTRAINT, GID_FIELD, GID_INDEX, GID_TABLE, SEP, gid

CLAUSES = ("list", ("list", "str"))


def declare(L):
    e, mb = L.e, L.mb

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
                e.match_of(
                    e.fld(fk, which),
                    "act_" + which,
                    e.seq(),
                    ("some", e.seq(ts(t, clause), ts(t, L.call("fk_action_sql", e.v("act_" + which))))),
                )
            )
        return e.seq(*out)

    def fk_refs(t, fk):
        """`( locals ) references `remote` ( remotes )` and the actions."""
        return e.seq(
            ts(t, "("),
            migrate_common.comma_ids(L, t, e.fld(fk, "fields"), "lf", lambda pr: L.at(pr, 0)),
            ts(t, ") references"),
            tid(t, e.call_m(ctx("table_sql_names"), "get", e.fld(fk, "remote_table"))),
            ts(t, "("),
            migrate_common.comma_ids(L, t, e.fld(fk, "fields"), "rf", lambda pr: L.at(pr, 1)),
            ts(t, ")"),
            fk_actions(t, fk),
        )

    # ---- field

    L.func(
        "column_definition",
        ("tup", "migrate_ctx", "str", "field"),
        "str",
        lambda: [
            e.let("path", L.new_list("str", L.cat(L.a(1), ".", L.g(L.a(2), "id")))),
            e.let("ft", L.g(L.a(2), "type")),
            e.let("out", tok()),
            ts(e.v("out"), L.call("to_sql_type", e.v("ft"))),
            L.ifel(e.fld(e.v("ft"), "type", "opt"), [ts(e.v("out"), "null")], [ts(e.v("out"), "not null")]),
            e.match_of(
                e.fld(e.v("ft"), "default"),
                "d",
                e.seq(),
                (
                    "some",
                    e.seq(
                        e.let(
                            "dsql",
                            L.call("migration_default_sql", e.tup(L.a(0), e.v("path"), L.a(1), L.a(2), e.v("d"))),
                        ),
                        ts(e.v("out"), "default ("),
                        ts(e.v("out"), e.v("dsql")),
                        ts(e.v("out"), ")"),
                    ),
                ),
            ),
            L.ret(L.m(e.v("out"), "text")),
        ],
    )

    def opt_eq(a, b, name, eqf):
        return L.match(
            a,
            name + "a",
            [
                (
                    "some",
                    L.match(b, name + "b", [("some", eqf(e.v(name + "a"), e.v(name + "b"))), ("none", L.false())]),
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
            e.let("t", L.g(e.fld(L.a(0), "def"), "type")),
            e.let("ot", L.g(e.fld(L.a(1), "def"), "type")),
            L.ret(
                L.or_(
                    L.not_(L.eq(e.fld(e.v("t"), "type", "opt"), e.fld(e.v("ot"), "type", "opt"))),
                    L.not_(
                        L.call(
                            "prim_eq",
                            e.tup(e.fld(e.v("t"), "type", "type", "type"), e.fld(e.v("ot"), "type", "type", "type")),
                        )
                    ),
                    L.not_(L.eq(e.fld(e.v("t"), "auto_increment"), e.fld(e.v("ot"), "auto_increment"))),
                    L.not_(L.call("opt_expr_eq", e.tup(e.fld(e.v("t"), "default"), e.fld(e.v("ot"), "default")))),
                    L.not_(opt_eq(e.fld(e.v("t"), "max_len"), e.fld(e.v("ot"), "max_len"), "ml", L.eq)),
                    L.not_(opt_eq(e.fld(e.v("t"), "precision"), e.fld(e.v("ot"), "precision"), "pr", L.eq)),
                    L.not_(opt_eq(e.fld(e.v("t"), "scale"), e.fld(e.v("ot"), "scale"), "sc", L.eq)),
                    L.not_(opt_eq(e.fld(e.v("t"), "variant"), e.fld(e.v("ot"), "variant"), "va", variant_eq)),
                )
            ),
        ],
    )

    def def_id(n):
        return L.g(e.fld(n, "def"), "id")

    L.func(
        "field_create_clauses",
        ("tup", "migrate_ctx", "node_field"),
        CLAUSES,
        lambda: [
            e.let(
                "definition",
                L.call("column_definition", e.tup(L.a(0), e.fld(L.a(1), "table_id"), e.fld(L.a(1), "def"))),
            ),
            e.let("c", tok()),
            ts(e.v("c"), "add column if not exists"),
            tid(e.v("c"), def_id(L.a(1))),
            ts(e.v("c"), e.v("definition")),
            L.ret(one(L.m(e.v("c"), "text"))),
        ],
    )
    L.func(
        "field_delete_clauses",
        "node_field",
        CLAUSES,
        lambda: [
            e.let("c", tok()),
            ts(e.v("c"), "drop column if exists"),
            tid(e.v("c"), def_id(e.v("arg"))),
            L.ret(one(L.m(e.v("c"), "text"))),
        ],
    )
    L.func(
        "field_update_clauses",
        ("tup", "migrate_ctx", "node_field", "node_field", "bool"),
        CLAUSES,
        lambda: [
            e.let("new", L.a(1)),
            e.let("old", L.a(2)),
            e.let("renamed", L.not_(L.eq(def_id(e.v("new")), def_id(e.v("old"))))),
            e.let("changed", L.call("column_changed", e.tup(e.v("new"), e.v("old")))),
            e.let("out", L.new_list(("list", "str"))),
            L.if_(
                L.and_(L.a(3), e.v("renamed"), e.v("changed")),
                e.let(
                    "definition",
                    L.call("column_definition", e.tup(L.a(0), e.fld(e.v("new"), "table_id"), e.fld(e.v("new"), "def"))),
                ),
                e.let("c", tok()),
                ts(e.v("c"), "change column if exists"),
                tid(e.v("c"), def_id(e.v("old"))),
                tid(e.v("c"), def_id(e.v("new"))),
                ts(e.v("c"), e.v("definition")),
                L.push(e.v("out"), L.new_list("str", L.m(e.v("c"), "text"))),
                L.ret(e.v("out")),
            ),
            L.if_(
                e.v("renamed"),
                e.let("c", tok()),
                ts(e.v("c"), "rename column if exists"),
                tid(e.v("c"), def_id(e.v("old"))),
                ts(e.v("c"), "to"),
                tid(e.v("c"), def_id(e.v("new"))),
                L.push(e.v("out"), L.new_list("str", L.m(e.v("c"), "text"))),
            ),
            L.if_(
                e.v("changed"),
                e.let(
                    "definition",
                    L.call("column_definition", e.tup(L.a(0), e.fld(e.v("new"), "table_id"), e.fld(e.v("new"), "def"))),
                ),
                e.let("c", tok()),
                ts(e.v("c"), "modify column if exists"),
                tid(e.v("c"), def_id(e.v("new"))),
                ts(e.v("c"), e.v("definition")),
                L.push(e.v("out"), L.new_list("str", L.m(e.v("c"), "text"))),
            ),
            L.ret(e.v("out")),
        ],
    )

    # ---- index

    L.func(
        "index_create_clauses",
        ("tup", "migrate_ctx", "node_index", "bool"),
        CLAUSES,
        lambda: [
            e.let("d", e.fld(L.a(1), "def")),
            e.let("out", L.new_list("str")),
            L.if_(
                L.a(2),
                e.let("drop", tok()),
                ts(e.v("drop"), "drop index if exists"),
                tid(e.v("drop"), L.g(e.v("d"), "id")),
                L.push(e.v("out"), L.m(e.v("drop"), "text")),
            ),
            e.let("c", tok()),
            ts(e.v("c"), "add"),
            L.if_(L.g(e.v("d"), "unique"), ts(e.v("c"), "unique")),
            ts(e.v("c"), "index"),
            L.if_(L.not_(L.a(2)), ts(e.v("c"), "if not exists")),
            tid(e.v("c"), L.g(e.v("d"), "id")),
            ts(e.v("c"), "("),
            migrate_common.comma_ids(L, e.v("c"), L.g(e.v("d"), "fields"), "xf", lambda k: k),
            ts(e.v("c"), ")"),
            L.push(e.v("out"), L.m(e.v("c"), "text")),
            L.ret(L.new_list(("list", "str"), e.v("out"))),
        ],
    )
    L.func(
        "index_delete_clauses",
        "node_index",
        CLAUSES,
        lambda: [
            e.let("c", tok()),
            ts(e.v("c"), "drop index if exists"),
            tid(e.v("c"), def_id(e.v("arg"))),
            L.ret(one(L.m(e.v("c"), "text"))),
        ],
    )
    L.func(
        "index_update_clauses",
        ("tup", "node_index", "node_index"),
        CLAUSES,
        lambda: [
            L.if_(L.eq(def_id(L.a(0)), def_id(L.a(1))), L.ret(L.new_list(("list", "str")))),
            e.let("c", tok()),
            ts(e.v("c"), "rename index if exists"),
            tid(e.v("c"), def_id(L.a(1))),
            ts(e.v("c"), "to"),
            tid(e.v("c"), def_id(L.a(0))),
            L.ret(one(L.m(e.v("c"), "text"))),
        ],
    )

    # ---- constraint

    L.func(
        "constraint_create_clauses",
        ("tup", "migrate_ctx", "node_constraint", "bool"),
        CLAUSES,
        lambda: [
            e.let("d", e.fld(L.a(1), "def")),
            e.let("out", L.new_list("str")),
            e.let("c", tok()),
            e.match_of(
                L.g(e.v("d"), "type"),
                "ct",
                None,
                (
                    "primary_key",
                    e.seq(
                        e.let("drop", tok()),
                        ts(e.v("drop"), "drop index if exists"),
                        tid(e.v("drop"), L.s("PRIMARY")),
                        L.push(e.v("out"), L.m(e.v("drop"), "text")),
                        ts(e.v("c"), "add primary key ("),
                        migrate_common.comma_ids(L, e.v("c"), e.fld(e.v("ct"), "fields"), "pf", lambda k: k),
                        ts(e.v("c"), ")"),
                    ),
                ),
                (
                    "foreign_key",
                    e.seq(
                        L.if_(
                            L.a(2),
                            e.let("drop", tok()),
                            ts(e.v("drop"), "drop foreign key if exists"),
                            tid(e.v("drop"), L.g(e.v("d"), "id")),
                            L.push(e.v("out"), L.m(e.v("drop"), "text")),
                        ),
                        ts(e.v("c"), "add constraint"),
                        tid(e.v("c"), L.g(e.v("d"), "id")),
                        ts(e.v("c"), "foreign key"),
                        L.if_(L.not_(L.a(2)), ts(e.v("c"), "if not exists")),
                        fk_refs(e.v("c"), e.v("ct")),
                    ),
                ),
            ),
            L.push(e.v("out"), L.m(e.v("c"), "text")),
            L.ret(L.new_list(("list", "str"), e.v("out"))),
        ],
    )
    L.func(
        "constraint_delete_clauses",
        "node_constraint",
        CLAUSES,
        lambda: [
            e.let("out", L.new_list("str")),
            e.match_of(
                L.g(e.fld(e.v("arg"), "def"), "type"),
                "_",
                None,
                (
                    "primary_key",
                    e.seq(
                        e.let("c", tok()),
                        ts(e.v("c"), "drop index if exists"),
                        tid(e.v("c"), L.s("PRIMARY")),
                        L.push(e.v("out"), L.m(e.v("c"), "text")),
                    ),
                ),
                (
                    "foreign_key",
                    e.seq(
                        e.let("c", tok()),
                        ts(e.v("c"), "drop foreign key if exists"),
                        tid(e.v("c"), def_id(e.v("arg"))),
                        L.push(e.v("out"), L.m(e.v("c"), "text")),
                        e.let("c2", tok()),
                        ts(e.v("c2"), "drop index if exists"),
                        tid(e.v("c2"), def_id(e.v("arg"))),
                        L.push(e.v("out"), L.m(e.v("c2"), "text")),
                    ),
                ),
            ),
            L.ret(L.new_list(("list", "str"), e.v("out"))),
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
                    L.g(e.fld(L.a(1), "def"), "type"),
                    "_",
                    [
                        ("primary_key", L.new_list(("list", "str"))),
                        (
                            "foreign_key",
                            L.val(
                                e.let("out", L.new_list(("list", "str"))),
                                L.each(L.call("constraint_delete_clauses", L.a(2)), "x", L.push(e.v("out"), e.v("x"))),
                                L.each(
                                    L.call("constraint_create_clauses", e.tup(L.a(0), L.a(1), L.a(3))),
                                    "x",
                                    L.push(e.v("out"), e.v("x")),
                                ),
                                e.v("out"),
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
        t = e.v("t")
        return [
            e.let("t", tok()),
            ts(t, "create table if not exists"),
            tid(t, L.g(d, "id")),
            ts(t, "("),
            L.cell("first", L.true()),
            L.each(
                L.g(d, "fields"),
                "f",
                L.if_(L.not_(L.cv("first")), ts(t, ",")),
                L.cset("first", L.false()),
                tid(t, L.g(e.v("f"), "id")),
                ts(t, L.call("column_definition", e.tup(L.a(0), L.g(n, "table_id"), e.v("f")))),
            ),
            L.each(
                L.g(n, "constraints"),
                "c",
                e.mb.labeled(
                    "cl",
                    e.seq(
                        e.match_of(
                            L.g(e.v("c"), "type"),
                            "fkc",
                            e.seq(),
                            (
                                "foreign_key",
                                L.if_(
                                    L.not_(L.eq(e.fld(e.v("fkc"), "remote_table"), L.g(n, "table_id"))),
                                    e.mb.return_label("cl"),
                                ),
                            ),
                        ),
                        L.if_(L.not_(L.cv("first")), ts(t, ",")),
                        L.cset("first", L.false()),
                        e.match_of(
                            L.g(e.v("c"), "type"),
                            "ct",
                            None,
                            (
                                "primary_key",
                                e.seq(
                                    ts(t, "primary key ("),
                                    migrate_common.comma_ids(L, t, e.fld(e.v("ct"), "fields"), "pf", lambda k: k),
                                    ts(t, ")"),
                                ),
                            ),
                            (
                                "foreign_key",
                                e.seq(
                                    ts(t, "constraint"),
                                    tid(t, L.g(e.v("c"), "id")),
                                    ts(t, "foreign key"),
                                    fk_refs(t, e.v("ct")),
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
                L.if_(L.g(e.v("ix"), "unique"), ts(t, "unique")),
                ts(t, "index"),
                tid(t, L.g(e.v("ix"), "id")),
                ts(t, "("),
                migrate_common.comma_ids(L, t, L.g(e.v("ix"), "fields"), "xf", lambda k: k),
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
            e.let("t", tok()),
            ts(e.v("t"), "drop table if exists"),
            tid(e.v("t"), L.g(L.g(L.a(1), "def"), "id")),
            L.push(ctx("statements"), L.m(e.v("t"), "text")),
        ],
    )
    L.func(
        "table_update",
        ("tup", "migrate_ctx", "node_table", "node_table"),
        None,
        lambda: [
            L.if_(
                L.not_(L.eq(L.g(L.g(L.a(2), "def"), "id"), L.g(L.g(L.a(1), "def"), "id"))),
                e.let("t", tok()),
                ts(e.v("t"), "rename table if exists"),
                tid(e.v("t"), L.g(L.g(L.a(2), "def"), "id")),
                ts(e.v("t"), "to"),
                tid(e.v("t"), L.g(L.g(L.a(1), "def"), "id")),
                L.push(ctx("statements"), L.m(e.v("t"), "text")),
            )
        ],
    )

    # ---- apply

    def child_desc(kind, n):
        return L.cat(kind + " ", e.fld(n, "table_id"), ".", def_id(n))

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
                                            e.tup(
                                                (
                                                    L.cat("table ", L.g(L.g(e.v("od"), "def"), "id"))
                                                    if kind == "table"
                                                    else child_desc(label, e.v("od"))
                                                ),
                                                (
                                                    L.cat("table ", L.g(L.g(e.v("nw"), "def"), "id"))
                                                    if kind == "table"
                                                    else child_desc(label, e.v("nw"))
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
                ("table", L.cat("table ", L.g(L.g(e.v("dn"), "def"), "id"))),
                ("field", child_desc("field", e.v("dn"))),
                ("constraint", child_desc("constraint", e.v("dn"))),
                ("index", child_desc("index", e.v("dn"))),
            ],
        )

    no_table = lambda: e.tup(L.s(""), L.new_list(("list", "str")))  # noqa: E731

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
                                e.v("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        e.tup(
                                            e.fld(e.v("x"), "table_id"),
                                            L.call("field_create_clauses", e.tup(L.a(0), e.v("x"))),
                                        ),
                                    ),
                                    (
                                        "index",
                                        e.tup(
                                            e.fld(e.v("x"), "table_id"),
                                            L.call("index_create_clauses", e.tup(L.a(0), e.v("x"), L.a(2))),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        e.tup(
                                            e.fld(e.v("x"), "table_id"),
                                            L.call("constraint_create_clauses", e.tup(L.a(0), e.v("x"), L.a(2))),
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "delete",
                            L.match(
                                e.v("o"),
                                "x",
                                [
                                    (
                                        "field",
                                        e.tup(e.fld(e.v("x"), "table_id"), L.call("field_delete_clauses", e.v("x"))),
                                    ),
                                    (
                                        "index",
                                        e.tup(e.fld(e.v("x"), "table_id"), L.call("index_delete_clauses", e.v("x"))),
                                    ),
                                    (
                                        "constraint",
                                        e.tup(
                                            e.fld(e.v("x"), "table_id"), L.call("constraint_delete_clauses", e.v("x"))
                                        ),
                                    ),
                                ],
                                no_table(),
                            ),
                        ),
                        (
                            "update",
                            L.match(
                                e.fld(e.v("o"), "new"),
                                "nw",
                                [
                                    (
                                        "field",
                                        L.match(
                                            e.fld(e.v("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "field",
                                                    e.tup(
                                                        e.fld(e.v("nw"), "table_id"),
                                                        L.call(
                                                            "field_update_clauses",
                                                            e.tup(L.a(0), e.v("nw"), e.v("od"), L.a(2)),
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
                                            e.fld(e.v("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "index",
                                                    e.tup(
                                                        e.fld(e.v("nw"), "table_id"),
                                                        L.call("index_update_clauses", e.tup(e.v("nw"), e.v("od"))),
                                                    ),
                                                )
                                            ],
                                            no_table(),
                                        ),
                                    ),
                                    (
                                        "constraint",
                                        L.match(
                                            e.fld(e.v("o"), "old"),
                                            "od",
                                            [
                                                (
                                                    "constraint",
                                                    e.tup(
                                                        e.fld(e.v("nw"), "table_id"),
                                                        L.call(
                                                            "constraint_update_clauses",
                                                            e.tup(L.a(0), e.v("nw"), e.v("od"), L.a(2)),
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
        return L.m(ctx("errs"), "err", e.tup(L.new_list("str"), msg))

    L.func(
        "node_apply",
        ("tup", "migrate_ctx", ("list", "op")),
        None,
        lambda: [
            L.if_(
                L.eq(L.len_(L.a(1)), L.int_(1)),
                e.match_of(
                    L.get(L.a(1), L.int_(0)),
                    "op0",
                    None,
                    (
                        "create",
                        e.match_of(
                            e.v("op0"),
                            "n0",
                            e.seq(),
                            ("table", e.seq(L.call("table_create", e.tup(L.a(0), e.v("n0"))), L.ret0())),
                        ),
                    ),
                    (
                        "delete",
                        e.match_of(
                            e.v("op0"),
                            "n0",
                            e.seq(),
                            ("table", e.seq(L.call("table_delete", e.tup(L.a(0), e.v("n0"))), L.ret0())),
                        ),
                    ),
                    (
                        "update",
                        e.match_of(
                            e.fld(e.v("op0"), "new"),
                            "n0",
                            e.seq(),
                            (
                                "table",
                                e.match_of(
                                    e.fld(e.v("op0"), "old"),
                                    "o0",
                                    e.seq(),
                                    (
                                        "table",
                                        e.seq(L.call("table_update", e.tup(L.a(0), e.v("n0"), e.v("o0"))), L.ret0()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("merged", L.lt(L.int_(1), L.len_(L.a(1)))),
            e.let("renamed_from", L.new_list("str")),
            e.let("renames", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(1),
                "op",
                e.match_of(
                    e.v("op"),
                    "u",
                    e.seq(),
                    (
                        "update",
                        e.match_of(
                            L.call("rename_pair", e.tup(e.fld(e.v("u"), "new"), e.fld(e.v("u"), "old"))),
                            "pr",
                            e.seq(),
                            (
                                "some",
                                L.if_(
                                    L.not_(L.eq(L.at(e.v("pr"), 0), L.at(e.v("pr"), 1))),
                                    L.push(e.v("renamed_from"), L.at(e.v("pr"), 0)),
                                    L.push(e.v("renames"), e.v("pr")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            L.cell("swap", L.false()),
            L.each(
                e.v("renames"),
                "rn",
                L.if_(contains(L, e.v("renamed_from"), lambda x: x, L.at(e.v("rn"), 1)), L.cset("swap", L.true())),
            ),
            L.if_(
                L.and_(e.v("merged"), L.cv("swap")),
                e.let("parts", L.new_list("str")),
                L.each(
                    e.v("renames"), "rn", L.push(e.v("parts"), L.cat(L.at(e.v("rn"), 0), " to ", L.at(e.v("rn"), 1)))
                ),
                err(
                    L.cat(
                        "These renames swap names, which can't be done safely in one migration step; rename through a"
                        " temporary name in an intermediate version instead: ",
                        L.join(e.v("parts"), ", "),
                    )
                ),
                L.ret0(),
            ),
            L.cell("table_id", L.none("str")),
            e.let("statements", L.new_list(("list", "str"))),
            L.each(
                L.a(1),
                "op",
                e.let("oc", L.call("op_clauses", e.tup(L.a(0), e.v("op"), e.v("merged")))),
                e.let("otid", L.at(e.v("oc"), 0)),
                L.if_(
                    L.or_(
                        L.eq(e.v("otid"), L.s("")),
                        L.match(
                            L.cv("table_id"),
                            "ct",
                            [("some", L.not_(L.eq(e.v("ct"), e.v("otid")))), ("none", L.false())],
                        ),
                    ),
                    e.let("parts", L.new_list("str")),
                    L.each(
                        L.a(1),
                        "dop",
                        L.push(
                            e.v("parts"),
                            L.match(
                                e.v("dop"),
                                "o",
                                [
                                    ("create", L.cat("create ", describe(e.v("o")))),
                                    ("delete", L.cat("delete ", describe(e.v("o")))),
                                    ("update", L.cat("update ", describe(e.fld(e.v("o"), "new")))),
                                ],
                            ),
                        ),
                    ),
                    err(
                        L.cat(
                            "These schema changes depend on each other and MariaDB can only make them together within"
                            " one table, split them across versions: ",
                            L.join(e.v("parts"), ", "),
                        )
                    ),
                    L.ret0(),
                ),
                L.if_(L.is_tag(L.cv("table_id"), ["none"]), L.cset("table_id", L.some("str", e.v("otid")))),
                L.each(L.at(e.v("oc"), 1), "cl", L.push(e.v("statements"), e.v("cl"))),
            ),
            L.if_(L.is_tag(L.cv("table_id"), ["none"]), L.ret0()),
            e.let("t_id", L.unwrap(L.cv("table_id"), "table id missing")),
            L.cell("groups", e.v("statements")),
            L.if_(
                e.v("merged"),
                e.let("flat", L.new_list("str")),
                L.each(
                    e.v("statements"),
                    "cl",
                    L.each(
                        e.v("cl"),
                        "c",
                        L.if_(L.not_(contains(L, e.v("flat"), lambda x: x, e.v("c"))), L.push(e.v("flat"), e.v("c"))),
                    ),
                ),
                L.cset("groups", L.new_list(("list", "str"), e.v("flat"))),
            ),
            L.each(
                L.cv("groups"),
                "cl",
                e.let("t", tok()),
                ts(e.v("t"), "alter table"),
                tid(e.v("t"), e.v("t_id")),
                L.cell("first", L.true()),
                L.each(
                    e.v("cl"),
                    "c",
                    L.if_(L.not_(L.cv("first")), ts(e.v("t"), ",")),
                    L.cset("first", L.false()),
                    ts(e.v("t"), e.v("c")),
                ),
                L.push(ctx("statements"), L.m(e.v("t"), "text")),
            ),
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
                                            L.call(
                                                "pairs_eq", e.tup(e.fld(e.v("x"), "fields"), e.fld(e.v("y"), "fields"))
                                            ),
                                            L.call(
                                                "fk_action_eq",
                                                e.tup(e.fld(e.v("x"), "on_delete"), e.fld(e.v("y"), "on_delete")),
                                            ),
                                            L.call(
                                                "fk_action_eq",
                                                e.tup(e.fld(e.v("x"), "on_update"), e.fld(e.v("y"), "on_update")),
                                            ),
                                            L.eq(e.fld(e.v("x"), "remote_table"), e.fld(e.v("y"), "remote_table")),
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
        return e.call_m(L.a(2), "has", key)

    def cmp(tag):
        return L.var("cmp", tag)

    def same_kind(kind, body):
        return L.match(L.a(1), "o", [(kind, body)], L.panic("compare across node kinds"))

    n, o = e.v("n"), e.v("o")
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
                                    created(gid(L, GID_TABLE, e.fld(n, "table_id"))),
                                    cmp("recreate"),
                                    L.cond(
                                        L.or_(
                                            L.not_(L.eq(def_id(n), def_id(o))),
                                            L.not_(L.eq(e.fld(n, "table_id"), e.fld(o, "table_id"))),
                                            L.call("column_changed", e.tup(n, o)),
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
                                        created(gid(L, GID_TABLE, e.fld(n, "table_id"))),
                                        L.not_(L.eq(L.g(e.fld(n, "def"), "unique"), L.g(e.fld(o, "def"), "unique"))),
                                        L.not_(strs_eq(e.fld(n, "fields_old_ids"), L.g(e.fld(o, "def"), "fields"))),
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
                                        created(gid(L, GID_TABLE, e.fld(n, "table_id"))),
                                        L.not_(
                                            L.call(
                                                "ctype_eq",
                                                e.tup(e.fld(n, "type_old_ids"), L.g(e.fld(o, "def"), "type")),
                                            )
                                        ),
                                        L.val(
                                            L.cell("any_created", L.false()),
                                            L.each(
                                                e.fld(n, "remote_keys"),
                                                "rk",
                                                L.if_(created(e.v("rk")), L.cset("any_created", L.true())),
                                            ),
                                            L.cv("any_created"),
                                        ),
                                        L.and_(
                                            L.is_tag(L.g(e.fld(n, "def"), "type"), ["foreign_key"]),
                                            L.not_(strs_eq(e.fld(n, "column_types"), e.fld(o, "column_types"))),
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
        return L.eq(e.fld(x, "table_id"), L.g(e.v("root"), "table_id"))

    def coalesce(create):
        x = e.v("x")
        absorbed_constraint = L.and_(
            same_table(x),
            L.match(
                L.g(e.fld(x, "def"), "type"),
                "cty",
                [
                    ("primary_key", L.true()),
                    ("foreign_key", L.eq(e.fld(e.v("cty"), "remote_table"), L.g(e.v("root"), "table_id"))),
                ],
            ),
        )

        def absorb(cond, extra):
            return L.cond(cond, L.val(*extra, L.none("node")), L.some("node", L.a(1)))

        cases = [
            ("field", absorb(same_table(x), [])),
            (
                "constraint",
                absorb(absorbed_constraint, [L.m(e.v("root"), "put_constraint", e.fld(x, "def"))] if create else []),
            ),
            ("index", absorb(same_table(x), [L.m(e.v("root"), "put_index", e.fld(x, "def"))] if create else [])),
            ("table", L.some("node", L.a(1))),
        ]
        return [L.ret(L.match(L.a(0), "root", [("table", L.match(L.a(1), "x", cases))], L.some("node", L.a(1))))]

    L.func("node_create_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(True))
    L.func("node_delete_coalesce", ("tup", "node", "node"), ("opt", "node"), lambda: coalesce(False))

    def scope(x):
        # the crate's `names` scope: the current table id for the old names, the old one for the new names
        return L.cond(
            L.a(1), e.fld(x, "table_id"), L.opt_or(e.fld(x, "table_renamed_from"), "trf", e.fld(x, "table_id"))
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
                                L.g(e.fld(n, "def"), "type"),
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
                    e.v("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.match(
                                L.g(L.g(n, "def"), "renamed_from"),
                                "rf",
                                [("some", L.some("str", gid(L, GID_TABLE, e.v("rf")))), ("none", L.none("str"))],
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
        return L.cond(L.lt(L.int_(0), L.len_(list_)), L.some(PAIR, e.tup(table, L.get(list_, L.int_(0)))), L.none(PAIR))

    def old_table(x):
        return L.opt_or(e.fld(x, "table_renamed_from"), "ltrf", e.fld(x, "table_id"))

    L.func(
        "leading_column_new",
        "node",
        ("opt", PAIR),
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "x",
                    [
                        ("index", first_with(e.fld(e.v("x"), "fields_old_ids"), old_table(e.v("x")))),
                        (
                            "constraint",
                            L.match(
                                e.fld(e.v("x"), "type_old_ids"),
                                "pk",
                                [("primary_key", first_with(e.fld(e.v("pk"), "fields"), old_table(e.v("x"))))],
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
    L.method("ocol", "set_kept", "()", None, lambda: [e.mb.set(L.inner("kept_key"), L.true())])
    L.method(
        "ocol",
        "or_needed",
        "bool",
        None,
        lambda: [e.mb.set(L.inner("needed_before"), L.or_(L.inner("needed_before"), e.v("arg")))],
    )
    L.func(
        "col_entry",
        ("tup", ("list", "ocol"), "str", "str"),
        "ocol",
        lambda: [
            e.let("k", L.cat(L.a(1), SEP, L.a(2))),
            e.match_of(
                find(L, L.a(0), lambda c: L.g(c, "key"), e.v("k"), "ocol"), "c", e.seq(), ("some", L.ret(e.v("c")))
            ),
            e.let(
                "c",
                L.new(
                    "ocol",
                    p("key", e.v("k")),
                    p("kept_key", L.false()),
                    p("needed_before", L.false()),
                    p("add_keys", L.new_list("int")),
                    p("remove_keys", L.new_list("int")),
                    p("add_need", L.new_list("int")),
                    p("remove_need", L.new_list("int")),
                ),
            ),
            sorted_put(L, L.a(0), e.v("c"), lambda c: L.g(c, "key")),
            L.ret(e.v("c")),
        ],
    )

    def col(table, column):
        return L.call("col_entry", e.tup(e.v("cols"), table, column))

    def field_old_column(x):
        return old_table(x), L.opt_or(L.g(e.fld(x, "def"), "renamed_from"), "frf", def_id(x))

    def auto(x):
        return e.fld(L.g(e.fld(x, "def"), "type"), "auto_increment")

    L.func(
        "node_ordering",
        ("tup", ("list", ("tup", "node", "int")), ("list", "op")),
        ("list", ("tup", "int", "int")),
        lambda: [
            e.let("cols", L.new_list("ocol")),
            L.each(
                L.a(0),
                "nw",
                e.let("nn", L.at(e.v("nw"), 0)),
                e.let("ni", L.at(e.v("nw"), 1)),
                e.match_of(
                    L.call("leading_column_new", e.v("nn")),
                    "lc",
                    e.seq(),
                    (
                        "some",
                        L.if_(
                            L.or_(L.eq(e.v("ni"), L.int_(-1)), L.is_tag(L.get(L.a(1), e.v("ni")), ["update"])),
                            L.m(col(L.at(e.v("lc"), 0), L.at(e.v("lc"), 1)), "set_kept"),
                        ),
                    ),
                ),
                L.if_(
                    L.eq(e.v("ni"), L.int_(-1)),
                    e.match_of(
                        e.v("nn"),
                        "x",
                        e.seq(),
                        ("field", L.m(col(*field_old_column(e.v("x"))), "or_needed", auto(e.v("x")))),
                    ),
                ),
            ),
            L.range_(
                L.len_(L.a(1)),
                "i",
                e.match_of(
                    L.get(L.a(1), e.v("i")),
                    "op",
                    None,
                    (
                        "create",
                        e.match_of(
                            e.v("op"),
                            "x",
                            e.match_of(
                                L.call("leading_column_new", e.v("op")),
                                "lc",
                                e.seq(),
                                (
                                    "some",
                                    L.push(L.g(col(L.at(e.v("lc"), 0), L.at(e.v("lc"), 1)), "add_keys"), e.v("i")),
                                ),
                            ),
                            (
                                "field",
                                L.if_(
                                    auto(e.v("x")), L.push(L.g(col(*field_old_column(e.v("x"))), "add_need"), e.v("i"))
                                ),
                            ),
                        ),
                    ),
                    (
                        "delete",
                        e.match_of(
                            e.v("op"),
                            "x",
                            e.seq(),
                            (
                                "field",
                                L.if_(
                                    auto(e.v("x")),
                                    e.let("dc", col(e.fld(e.v("x"), "table_id"), def_id(e.v("x")))),
                                    L.m(e.v("dc"), "or_needed", L.true()),
                                    L.push(L.g(e.v("dc"), "remove_need"), e.v("i")),
                                ),
                            ),
                            (
                                "index",
                                L.if_(
                                    L.lt(L.int_(0), L.len_(L.g(e.fld(e.v("x"), "def"), "fields"))),
                                    L.push(
                                        L.g(
                                            col(
                                                e.fld(e.v("x"), "table_id"),
                                                L.get(L.g(e.fld(e.v("x"), "def"), "fields"), L.int_(0)),
                                            ),
                                            "remove_keys",
                                        ),
                                        e.v("i"),
                                    ),
                                ),
                            ),
                            (
                                "constraint",
                                e.match_of(
                                    L.g(e.fld(e.v("x"), "def"), "type"),
                                    "pk",
                                    e.seq(),
                                    (
                                        "primary_key",
                                        L.if_(
                                            L.lt(L.int_(0), L.len_(e.fld(e.v("pk"), "fields"))),
                                            L.push(
                                                L.g(
                                                    col(
                                                        e.fld(e.v("x"), "table_id"),
                                                        L.get(e.fld(e.v("pk"), "fields"), L.int_(0)),
                                                    ),
                                                    "remove_keys",
                                                ),
                                                e.v("i"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    (
                        "update",
                        e.match_of(
                            e.fld(e.v("op"), "new"),
                            "nf",
                            e.seq(),
                            (
                                "field",
                                e.match_of(
                                    e.fld(e.v("op"), "old"),
                                    "of",
                                    e.seq(),
                                    (
                                        "field",
                                        e.seq(
                                            e.let("uc", col(e.fld(e.v("of"), "table_id"), def_id(e.v("of")))),
                                            L.m(e.v("uc"), "or_needed", auto(e.v("of"))),
                                            L.if_(
                                                L.and_(auto(e.v("of")), L.not_(auto(e.v("nf")))),
                                                L.push(L.g(e.v("uc"), "remove_need"), e.v("i")),
                                            ),
                                            L.if_(
                                                L.and_(L.not_(auto(e.v("of"))), auto(e.v("nf"))),
                                                L.push(L.g(e.v("uc"), "add_need"), e.v("i")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("out", L.new_list(("tup", "int", "int"))),
            L.each(
                e.v("cols"),
                "c",
                e.mb.labeled(
                    "oc",
                    e.seq(
                        L.if_(L.g(e.v("c"), "kept_key"), e.mb.return_label("oc")),
                        L.if_(
                            L.g(e.v("c"), "needed_before"),
                            L.each(
                                L.g(e.v("c"), "remove_keys"),
                                "rm",
                                L.each(
                                    L.g(e.v("c"), "add_keys"), "ad", L.push(e.v("out"), e.tup(e.v("ad"), e.v("rm")))
                                ),
                                L.each(
                                    L.g(e.v("c"), "remove_need"), "ad", L.push(e.v("out"), e.tup(e.v("ad"), e.v("rm")))
                                ),
                            ),
                        ),
                        L.each(
                            L.g(e.v("c"), "add_need"),
                            "nd",
                            L.each(L.g(e.v("c"), "add_keys"), "ad", L.push(e.v("out"), e.tup(e.v("ad"), e.v("nd")))),
                        ),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )

    # ---- the per-version checks of `generate`

    def b2i(x):
        return mb.as_(x, mb.types_int())

    def u2l(x):
        return mb.as_(x, mb.types_long())

    def verr(*parts):
        return L.m(L.a(0), "err", e.tup(e.v("tpath"), L.cat(*parts)))

    def prim_of(field):
        return e.fld(L.g(field, "type"), "type", "type", "type")

    L.func(
        "field_unbounded",
        "field",
        "bool",
        lambda: [
            e.let("ft", L.g(e.v("arg"), "type")),
            L.ret(
                L.match(
                    e.fld(e.v("ft"), "variant"),
                    "v",
                    [
                        (
                            "some",
                            L.is_tag(
                                e.v("v"), ["tiny_text", "text", "medium_text", "tiny_blob", "blob", "medium_blob"]
                            ),
                        ),
                        (
                            "none",
                            L.and_(
                                L.is_tag(e.fld(e.v("ft"), "type", "type", "type"), ["string", "bytes"]),
                                L.is_tag(e.fld(e.v("ft"), "max_len"), ["none"]),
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
                e.match_of(
                    find(L, L.g(L.a(2), "fields"), lambda x: L.g(x, "id"), e.v("f"), "field"),
                    "fl",
                    e.seq(),
                    (
                        "some",
                        L.if_(
                            L.call("field_unbounded", e.v("fl")),
                            L.m(
                                L.a(0), "err", e.tup(L.a(1), L.cat("Field ", e.v("f"), " is used in ", L.a(4), KEY_MSG))
                            ),
                        ),
                    ),
                ),
            )
        ],
    )

    def field_checks():
        f = e.v("f")
        ft = L.g(f, "type")
        fid = L.g(f, "id")
        base = prim_of(f)
        return [
            e.let("is_time", L.is_tag(base, [t for t, k in TEMPORAL.items() if k in ("datetime", "time")])),
            e.let("is_decimal", L.is_tag(base, ["decimal"])),
            e.match_of(
                e.fld(ft, "precision"),
                "pr0",
                e.seq(),
                (
                    "some",
                    e.seq(
                        e.let("pr", b2i(e.v("pr0"))),
                        L.ifel(
                            L.and_(e.v("is_time"), L.lt(L.int_(6), e.v("pr"))),
                            [
                                verr(
                                    "Field ",
                                    fid,
                                    " has precision ",
                                    L.to_s(e.v("pr")),
                                    ", but MariaDB's maximum for datetimes and times is 6",
                                )
                            ],
                            [
                                L.ifel(
                                    L.and_(
                                        e.v("is_decimal"),
                                        L.or_(L.lt(e.v("pr"), L.int_(1)), L.lt(L.int_(65), e.v("pr"))),
                                    ),
                                    [
                                        verr(
                                            "Field ",
                                            fid,
                                            " has precision ",
                                            L.to_s(e.v("pr")),
                                            ", but MariaDB decimals have a precision from 1 to 65",
                                        )
                                    ],
                                    [
                                        L.if_(
                                            L.and_(L.not_(e.v("is_time")), L.not_(e.v("is_decimal"))),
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
            e.match_of(
                e.fld(ft, "scale"),
                "sc0",
                e.seq(),
                (
                    "some",
                    e.seq(
                        e.let("sc", b2i(e.v("sc0"))),
                        L.ifel(
                            L.not_(e.v("is_decimal")),
                            [verr("Field ", fid, " has a scale but isn't a decimal field")],
                            [
                                e.match_of(
                                    e.fld(ft, "precision"),
                                    "pr1",
                                    None,
                                    (
                                        "some",
                                        L.if_(
                                            L.or_(L.lt(L.int_(38), e.v("sc")), L.lt(b2i(e.v("pr1")), e.v("sc"))),
                                            verr(
                                                "Field ",
                                                fid,
                                                " has scale ",
                                                L.to_s(e.v("sc")),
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
                e.fld(ft, "auto_increment"),
                L.if_(
                    L.not_(L.is_tag(base, ["i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"])),
                    verr("Field ", fid, " is auto increment but isn't an integer field"),
                ),
                L.if_(e.fld(ft, "type", "opt"), verr("Field ", fid, " is auto increment but optional")),
                L.if_(L.is_some(e.fld(ft, "default")), verr("Field ", fid, " is auto increment but has a default")),
                L.push(e.v("auto_fields"), fid),
            ),
            e.let(
                "variant_ok",
                L.match(
                    e.fld(ft, "variant"),
                    "vr",
                    [
                        (
                            "some",
                            L.match(
                                e.v("vr"),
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
                L.not_(e.v("variant_ok")),
                verr(
                    "Field ",
                    fid,
                    " has variant ",
                    L.call("opt_variant_debug", e.fld(ft, "variant")),
                    " which doesn't match its type",
                ),
            ),
            e.match_of(
                e.fld(ft, "variant"),
                "vr2",
                None,
                (
                    "some",
                    L.ifel(
                        L.is_tag(e.v("vr2"), ["char", "binary"]),
                        [
                            e.match_of(
                                e.fld(ft, "max_len"),
                                "ml",
                                e.seq(),
                                (
                                    "some",
                                    L.if_(
                                        L.lt(L.long(255), u2l(e.v("ml"))),
                                        verr("Field ", fid, " is fixed length, which MariaDB limits to 255"),
                                    ),
                                ),
                            )
                        ],
                        [
                            L.if_(
                                L.is_some(e.fld(ft, "max_len")),
                                verr(
                                    "Field ",
                                    fid,
                                    " has a max length, but its type (",
                                    L.call("opt_variant_debug", e.fld(ft, "variant")),
                                    ") doesn't take one",
                                ),
                            )
                        ],
                    ),
                ),
                (
                    "none",
                    L.if_(
                        L.and_(L.is_some(e.fld(ft, "max_len")), L.not_(L.is_tag(base, ["string", "bytes"]))),
                        verr("Field ", fid, " has a max length but isn't a string or bytes field"),
                    ),
                ),
            ),
        ]

    def is_set_null(action, bind):
        return L.match(action, bind, [("some", L.is_tag(e.v(bind), ["set_null"])), ("none", L.false())])

    def key_fields(fields, what):
        return L.call("key_fields", e.tup(L.a(0), e.v("tpath"), e.v("t"), fields, what))

    L.func(
        "validate_version",
        ("tup", "errs", ("list", "str"), "version"),
        None,
        lambda: [
            L.each(
                L.g(L.a(2), "tables"),
                "t",
                e.let("tpath", L.call("path_push", e.tup(L.a(1), L.cat("Table ", L.g(e.v("t"), "id"))))),
                e.let("auto_fields", L.new_list("str")),
                L.each(L.g(e.v("t"), "fields"), "f", *field_checks()),
                L.if_(
                    L.lt(L.int_(1), L.len_(e.v("auto_fields"))),
                    e.let("quoted", L.new_list("str")),
                    L.each(e.v("auto_fields"), "af", L.push(e.v("quoted"), L.cat('"', e.v("af"), '"'))),
                    verr(
                        "MariaDB only allows one auto increment field per table, but this has [",
                        L.join(e.v("quoted"), ", "),
                        "]",
                    ),
                ),
                e.let("keyed_first", L.new_list("str")),
                L.each(
                    L.g(e.v("t"), "constraints"),
                    "c",
                    e.match_of(
                        L.g(e.v("c"), "type"),
                        "ct",
                        None,
                        (
                            "primary_key",
                            e.seq(
                                key_fields(e.fld(e.v("ct"), "fields"), L.cat("primary key ", L.g(e.v("c"), "id"))),
                                L.if_(
                                    L.lt(L.int_(0), L.len_(e.fld(e.v("ct"), "fields"))),
                                    L.push(e.v("keyed_first"), L.get(e.fld(e.v("ct"), "fields"), L.int_(0))),
                                ),
                            ),
                        ),
                        (
                            "foreign_key",
                            e.seq(
                                e.let("locals", L.new_list("str")),
                                L.each(e.fld(e.v("ct"), "fields"), "pr", L.push(e.v("locals"), L.at(e.v("pr"), 0))),
                                key_fields(e.v("locals"), L.cat("foreign key ", L.g(e.v("c"), "id"))),
                                L.if_(
                                    L.or_(
                                        is_set_null(e.fld(e.v("ct"), "on_delete"), "odl"),
                                        is_set_null(e.fld(e.v("ct"), "on_update"), "oup"),
                                    ),
                                    L.each(
                                        e.v("locals"),
                                        "l",
                                        e.match_of(
                                            find(L, L.g(e.v("t"), "fields"), lambda x: L.g(x, "id"), e.v("l"), "field"),
                                            "lf",
                                            e.seq(),
                                            (
                                                "some",
                                                L.if_(
                                                    L.not_(e.fld(L.g(e.v("lf"), "type"), "type", "opt")),
                                                    verr(
                                                        "Foreign key ",
                                                        L.g(e.v("c"), "id"),
                                                        " sets field ",
                                                        e.v("l"),
                                                        " to null, but the field isn't optional",
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                e.match_of(
                                    find(
                                        L,
                                        L.g(L.a(2), "tables"),
                                        lambda x: L.g(x, "id"),
                                        e.fld(e.v("ct"), "remote_table"),
                                        "table",
                                    ),
                                    "rt",
                                    e.seq(),
                                    (
                                        "some",
                                        L.each(
                                            e.fld(e.v("ct"), "fields"),
                                            "pr",
                                            e.match_of(
                                                find(
                                                    L,
                                                    L.g(e.v("rt"), "fields"),
                                                    lambda x: L.g(x, "id"),
                                                    L.at(e.v("pr"), 1),
                                                    "field",
                                                ),
                                                "rf",
                                                e.seq(),
                                                (
                                                    "some",
                                                    L.if_(
                                                        L.call("field_unbounded", e.v("rf")),
                                                        verr(
                                                            "Foreign key ",
                                                            L.g(e.v("c"), "id"),
                                                            " references field ",
                                                            e.fld(e.v("ct"), "remote_table"),
                                                            ".",
                                                            L.at(e.v("pr"), 1),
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
                    L.g(e.v("t"), "indices"),
                    "ix",
                    L.if_(
                        L.not_(L.g(e.v("ix"), "unique")),
                        key_fields(L.g(e.v("ix"), "fields"), L.cat("index ", L.g(e.v("ix"), "id"))),
                    ),
                    L.if_(
                        L.lt(L.int_(0), L.len_(L.g(e.v("ix"), "fields"))),
                        L.push(e.v("keyed_first"), L.get(L.g(e.v("ix"), "fields"), L.int_(0))),
                    ),
                ),
                L.each(
                    e.v("auto_fields"),
                    "af",
                    L.if_(
                        L.not_(contains(L, e.v("keyed_first"), lambda x: x, e.v("af"))),
                        verr(
                            "MariaDB requires auto increment fields to be the first field in the primary key or an"
                            " index, but ",
                            e.v("af"),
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
                e.v("arg"),
                "st",
                L.each(
                    e.call(mb.eval_str_utf8(), e.v("st")),
                    "b",
                    fnv_step(mb.operator_and(mb.as_(e.v("b"), mb.types_long()), L.long(255))),
                ),
                fnv_step(L.long(0)),
            ),
            e.let("hex", e.call(mb.eval_str_utf8(), e.s("0123456789abcdef"))),
            e.let("out", e.list_new(mb.types_byte())),
            L.range_(
                L.int_(16),
                "i",
                e.let(
                    "nib",
                    mb.operator_and(
                        mb.operator_ushr(
                            L.cv("h"), mb.as_(mb.operator_mul(L.sub(L.int_(15), e.v("i")), L.int_(4)), mb.types_long())
                        ),
                        L.long(15),
                    ),
                ),
                L.push(e.v("out"), L.get(e.v("hex"), e.call_m(e.v("nib"), "wrap", mb.types_int()))),
            ),
            L.ret(L.call("utf8", e.v("out"))),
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
                L.call("validate_version", e.tup(e.v("errs"), e.v("path"), e.v("version"))),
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
                e.let("stmts", L.g(e.v("state"), "statements")),
                L.push(
                    e.v("versions"),
                    L.mk(
                        "migration_version",
                        p("version", e.v("vi")),
                        p("statements", e.v("stmts")),
                        p("hash", L.call("statements_hash", e.v("stmts"))),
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
                                    "create table if not exists `__good_version` (`rid` int primary key, `version`"
                                    " bigint not null, `step` bigint not null, `hash` varchar(16) not null)"
                                ),
                                L.s(
                                    "insert into `__good_version` (`rid`, `version`, `step`, `hash`) values (0, -1, 0,"
                                    " '') on duplicate key update `rid` = `rid`"
                                ),
                            ),
                        ),
                        p("lock", L.s("select get_lock(concat('good_ormning_', md5(database())), 31536000)")),
                        p("unlock", L.s("select release_lock(concat('good_ormning_', md5(database())))")),
                        p("get_version", L.s("select `version`, `step`, `hash` from `__good_version` where `rid` = 0")),
                        p("get_schema_version", L.s("select `version` from `__good_version` where `rid` = 0")),
                        p("set_step", L.s("update `__good_version` set `step` = ?, `hash` = ? where `rid` = 0")),
                        p(
                            "set_version",
                            L.s("update `__good_version` set `version` = ?, `step` = 0, `hash` = '' where `rid` = 0"),
                        ),
                        p("versions", e.v("versions")),
                    ),
                )
            ),
        ],
    )
