"""Schema-part builders shared by the good-ormning dialects: graph ids, the `type` record family of sqlite and pg
(whose `Type` carries the `arr` flag) and its functions, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `<dialect>::types`, `<dialect>::schema` and
`<dialect>::graph`)."""

import functools

from ..eco_mb import p
from . import graphmigrate
from .common import contains, find, sorted_put

GID_CONSTRAINT = "0"
GID_FIELD = "1"
GID_INDEX = "2"
GID_TABLE = "3"
SEP = "\x01"


def gid(L, kind, *parts):
    """A graph id's sortable key: the crate's GraphId variant order, then its strings."""
    out = [kind]
    for i, x in enumerate(parts):
        if i > 0:
            out.append(SEP)
        out.append(x)
    return L.cat(*out)


def opt_str_eq(L, a, b):
    e = L.e
    return L.match(
        a,
        "oa",
        [
            ("some", L.match(b, "ob", [("some", L.eq(e.v("oa"), e.v("ob"))), ("none", L.false())])),
            ("none", L.is_tag(b, ["none"])),
        ],
    )


def bool_text(L, x):
    return L.cond(x, L.s("true"), L.s("false"))


def mk_type(L, tag, custom=None, opt=False, arr=False):
    """A `Type` (sqlite, pg) of the prim `tag`."""
    return L.mk(
        "type",
        p("arr", L.true() if arr else L.false()),
        p("opt", L.true() if opt else L.false()),
        p(
            "type",
            L.mk(
                "type_simple",
                p("custom", custom if custom is not None else L.none("str")),
                p("type", L.var("type_prim", tag)),
            ),
        ),
    )


def with_flag(L, src, flag, value):
    """The `Type` (sqlite, pg) `src` with its `flag` (`arr` or `opt`) set to `value`."""
    e = L.e
    fields = {"arr": e.fld(src, "arr"), "opt": e.fld(src, "opt")}
    fields[flag] = value
    return L.mk("type", p("arr", fields["arr"]), p("opt", fields["opt"]), p("type", e.fld(src, "type")))


def check_open(L, version):
    return L.if_(L.g(version, "built"), L.panic("Version already built"))


def version_of(L, obj, x):
    if obj in ("table", "custom_type"):
        return L.g(x, "version")
    return L.g(L.g(x, "table"), "version")


def new_field(L, table, key, id_, type_):
    return L.new(
        "field", p("table", table), p("key", key), p("id", id_), p("renamed_from", L.none("str")), p("type", type_)
    )


def field_keys(L, fields):
    e = L.e
    return [
        e.let("keys", L.new_list("str")),
        L.each(fields, "f", L.push(e.v("keys"), L.g(e.v("f"), "key"))),
    ]


def put_constraint(L, id_of, type_):
    """`table_*` constraint body tail: the constraint `id_of()` (made after the table expr) of the table `arg.0`, put
    in its constraints."""
    e = L.e
    return [
        e.let(
            "c",
            L.new(
                "constraint", p("table", L.a(0)), p("id", id_of()), p("renamed_from", L.none("str")), p("type", type_)
            ),
        ),
        sorted_put(L, L.g(L.a(0), "constraints"), e.v("c"), lambda c: L.g(c, "id")),
        L.ret(e.v("c")),
    ]


def copy_list(L, spec, src, name):
    e = L.e
    return [e.let(name, L.new_list(spec)), L.each(src, name + "_x", L.push(e.v(name), e.v(name + "_x")))]


def old_field_id(L, table, fkey):
    """The pre-rename key of the field `fkey` of `table`."""
    f = L.unwrap(find(L, L.g(table, "fields"), lambda f: L.g(f, "key"), fkey, "field"), "field missing")
    return L.opt_or(L.g(f, "renamed_from"), "ofr", fkey)


def declare_types(L, prims, prim_debug, sql_type, user_prims, user_prim_tag, declare_prim_rules):
    """The `Type` (sqlite, pg) family: `prims` the prim tags, `prim_debug`/`sql_type` their Debug names and SQL types,
    `user_prims` the `type_<x>`/`field_<x>` constructors (`user_prim_tag` renaming some), `declare_prim_rules(L)` (or
    None) the dialect's prim functions declared after `to_sql_type`."""
    e = L.e
    L.enum("type_prim", prims)
    L.record("type_simple", [("custom", ("opt", "str")), ("type", "type_prim")])
    L.record("type", [("arr", "bool"), ("opt", "bool"), ("type", "type_simple")])
    L.record("field_type", [("migration_default", ("opt", "expr")), ("type", "type")])

    # ---- types

    L.func(
        "prim_eq",
        ("tup", "type_prim", "type_prim"),
        "bool",
        lambda: [
            L.ret(
                L.match(
                    L.a(0),
                    "_",
                    [(t, L.is_tag(L.a(1), [t])) for t in prims],
                )
            )
        ],
    )
    L.func(
        "prim_debug",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(prim_debug[t])) for t in prims]))],
    )
    L.func(
        "to_sql_type",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(e.v("arg"), "_", [(t, L.s(sql_type[t])) for t in prims]))],
    )
    if declare_prim_rules is not None:
        declare_prim_rules(L)

    L.func(
        "opt_str_eq", ("tup", ("opt", "str"), ("opt", "str")), "bool", lambda: [L.ret(opt_str_eq(L, L.a(0), L.a(1)))]
    )
    L.func(
        "type_eq",
        ("tup", "type", "type"),
        "bool",
        lambda: [
            L.ret(
                L.and_(
                    L.eq(e.fld(L.a(0), "arr"), e.fld(L.a(1), "arr")),
                    L.eq(e.fld(L.a(0), "opt"), e.fld(L.a(1), "opt")),
                    L.call("opt_str_eq", e.tup(e.fld(L.a(0), "type", "custom"), e.fld(L.a(1), "type", "custom"))),
                    L.call("prim_eq", e.tup(e.fld(L.a(0), "type", "type"), e.fld(L.a(1), "type", "type"))),
                )
            )
        ],
    )

    L.func(
        "type_debug",
        "type",
        "str",
        lambda: [
            L.ret(
                L.cat(
                    "Type { arr: ",
                    bool_text(L, L.arg("arr")),
                    ", opt: ",
                    bool_text(L, L.arg("opt")),
                    ", type_: SimpleType { custom: ",
                    L.match(
                        L.arg("type", "custom"),
                        "c",
                        [("some", L.cat("Some(", L.call("str_debug", e.v("c")), ")")), ("none", L.s("None"))],
                    ),
                    ", type_: ",
                    L.call("prim_debug", L.arg("type", "type")),
                    " } }",
                )
            )
        ],
    )

    L.mk_type = functools.partial(mk_type, L)
    for name in user_prims:
        tag = user_prim_tag.get(name, name)
        L.func("type_" + name, "()", "type", lambda tag=tag: [L.ret(mk_type(L, tag))])
        L.func(
            "field_" + name,
            "()",
            "field_type",
            lambda tag=tag: [
                L.ret(L.mk("field_type", p("migration_default", L.none("expr")), p("type", mk_type(L, tag))))
            ],
        )

    L.with_flag = functools.partial(with_flag, L)
    L.func("type_opt", "type", "type", lambda: [L.ret(with_flag(L, e.v("arg"), "opt", L.true()))])
    L.func("type_arr", "type", "type", lambda: [L.ret(with_flag(L, e.v("arg"), "arr", L.true()))])
    L.func(
        "field_opt",
        "field_type",
        "field_type",
        lambda: [
            L.ret(
                L.mk(
                    "field_type",
                    p("migration_default", L.arg("migration_default")),
                    p("type", with_flag(L, L.arg("type"), "opt", L.true())),
                )
            )
        ],
    )
    L.func(
        "field_migrate_fill",
        ("tup", "field_type", "expr"),
        "field_type",
        lambda: [
            L.ret(L.mk("field_type", p("migration_default", L.some("expr", L.a(1))), p("type", e.fld(L.a(0), "type"))))
        ],
    )


def declare_versions(L):
    """The version builder up to `table_field`."""
    e = L.e

    L.record("pk", [("fields", ("list", "str"))])
    L.record("fk", [("fields", ("list", ("tup", "str", "str"))), ("remote_table", "str")])
    L.union("ctype", [("foreign_key", "fk"), ("primary_key", "pk")])
    L.obj(
        "version",
        [("tables", ("list", "table")), ("custom_types", ("list", "custom_type")), ("built", "bool")],
        getters=["tables", "custom_types", "built"],
    )
    L.obj(
        "table",
        [
            ("version", "version"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "field")),
            ("indices", ("list", "index")),
            ("constraints", ("list", "constraint")),
        ],
    )
    L.obj(
        "field",
        [("table", "table"), ("key", "str"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "field_type")],
    )
    L.obj(
        "index",
        [
            ("table", "table"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "str")),
            ("unique", "bool"),
        ],
    )
    L.obj("constraint", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "ctype")])
    L.obj(
        "custom_type",
        [("version", "version"), ("id", "str"), ("renamed_from", ("opt", "str")), ("custom", "str"), ("base", "type")],
    )

    L.func(
        "version_new",
        "()",
        "version",
        lambda: [
            L.ret(
                L.new(
                    "version",
                    p("tables", L.new_list("table")),
                    p("custom_types", L.new_list("custom_type")),
                    p("built", L.false()),
                )
            )
        ],
    )
    # A table needs its version: tables are made by a function over the version object.
    L.func(
        "version_table",
        ("tup", "version", "str"),
        "table",
        lambda: [
            check_open(L, L.a(0)),
            L.if_(
                contains(L, L.g(L.a(0), "tables"), lambda t: L.g(t, "id"), L.a(1)),
                L.panic("Table ", L.a(1), " already exists"),
            ),
            e.let(
                "t",
                L.new(
                    "table",
                    p("version", L.a(0)),
                    p("id", L.a(1)),
                    p("renamed_from", L.none("str")),
                    p("fields", L.new_list("field")),
                    p("indices", L.new_list("index")),
                    p("constraints", L.new_list("constraint")),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "tables"), e.v("t"), lambda t: L.g(t, "id")),
            L.ret(e.v("t")),
        ],
    )
    L.func(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(L, L.a(0)),
            e.let(
                "c",
                L.new(
                    "custom_type",
                    p("version", L.a(0)),
                    p("id", L.a(1)),
                    p("renamed_from", L.none("str")),
                    p("custom", L.a(2)),
                    p("base", L.a(3)),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "custom_types"), e.v("c"), lambda c: L.g(c, "id")),
            L.ret(e.v("c")),
        ],
    )
    L.method("version", "seal", "()", None, lambda: [e.mb.set(L.inner("built"), L.true())])
    L.func("version_build", "version", None, lambda: [check_open(L, e.v("arg")), L.m(e.v("arg"), "seal")])
    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.method(
            obj, "set_renamed_from", "str", None, lambda: [e.mb.set(L.inner("renamed_from"), L.some("str", e.v("arg")))]
        )

    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.func(
            obj + "_renamed_from",
            ("tup", obj, "str"),
            None,
            lambda obj=obj: [check_open(L, version_of(L, obj, L.a(0))), L.m(L.a(0), "set_renamed_from", L.a(1))],
        )
    L.func(
        "custom_type_field_type",
        "custom_type",
        "field_type",
        lambda: [
            e.let("base", L.g(e.v("arg"), "base")),
            L.ret(
                L.mk(
                    "field_type",
                    p("migration_default", L.none("expr")),
                    p(
                        "type",
                        L.mk(
                            "type",
                            p("arr", e.fld(e.v("base"), "arr")),
                            p("opt", e.fld(e.v("base"), "opt")),
                            p(
                                "type",
                                L.mk(
                                    "type_simple",
                                    p("custom", L.some("str", L.g(e.v("arg"), "custom"))),
                                    p("type", e.fld(e.v("base"), "type", "type")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ],
    )

    L.func(
        "table_field",
        ("tup", "table", "str", "field_type"),
        "field",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            L.if_(
                contains(L, L.g(L.a(0), "fields"), lambda f: L.g(f, "key"), L.a(1)),
                L.panic("Field ", L.a(1), " already exists on table ", L.g(L.a(0), "id")),
            ),
            e.let("f", new_field(L, L.a(0), L.a(1), L.a(1), L.a(2))),
            sorted_put(L, L.g(L.a(0), "fields"), e.v("f"), lambda f: L.g(f, "key")),
            L.ret(e.v("f")),
        ],
    )


def declare_nodes(L, node_constraint_extra):
    """Indices, constraints and the migration graph node types; `node_constraint_extra` the dialect's additional
    `node_constraint` fields."""
    e = L.e
    for name, unique in [("index", False), ("unique_index", True)]:
        L.func(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(L, L.g(L.a(0), "version")),
                *field_keys(L, L.a(2)),
                e.let(
                    "i",
                    L.new(
                        "index",
                        p("table", L.a(0)),
                        p("id", L.a(1)),
                        p("renamed_from", L.none("str")),
                        p("fields", e.v("keys")),
                        p("unique", L.true() if unique else L.false()),
                    ),
                ),
                sorted_put(L, L.g(L.a(0), "indices"), e.v("i"), lambda i: L.g(i, "id")),
                L.ret(e.v("i")),
            ],
        )

    L.func(
        "table_primary_key",
        ("tup", "table", "str", ("list", "field")),
        "constraint",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            *field_keys(L, L.a(2)),
            *put_constraint(L, lambda: L.a(1), L.var("ctype", "primary_key", L.mk("pk", p("fields", e.v("keys"))))),
        ],
    )
    L.func(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            e.let("remote", L.g(L.g(L.at(L.get(L.a(2), L.int_(0)), 1), "table"), "id")),
            e.let("pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(2),
                "pr",
                L.push(e.v("pairs"), e.tup(L.g(L.at(e.v("pr"), 0), "key"), L.g(L.at(e.v("pr"), 1), "key"))),
            ),
            *put_constraint(
                L,
                lambda: L.a(1),
                L.var("ctype", "foreign_key", L.mk("fk", p("fields", e.v("pairs")), p("remote_table", e.v("remote")))),
            ),
        ],
    )

    # ---- migration nodes

    L.obj(
        "node_table",
        [
            ("def", "table"),
            ("table_id", "str"),
            ("constraints", ("list", "constraint")),
            ("indices", ("list", "index")),
        ],
    )
    L.record("node_field", [("def", "field"), ("table_id", "str"), ("table_renamed_from", ("opt", "str"))])
    L.record(
        "node_index",
        [
            ("def", "index"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("fields_old_ids", ("list", "str")),
        ],
    )
    L.record(
        "node_constraint",
        [
            ("def", "constraint"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("type_old_ids", "ctype"),
            *node_constraint_extra,
        ],
    )
    L.union(
        "node",
        [("constraint", "node_constraint"), ("field", "node_field"), ("index", "node_index"), ("table", "node_table")],
    )
    L.method(
        "node_table",
        "put_constraint",
        "constraint",
        None,
        lambda: [sorted_put(L, L.inner("constraints"), e.v("arg"), lambda c: L.g(c, "id"))],
    )
    L.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [sorted_put(L, L.inner("indices"), e.v("arg"), lambda i: L.g(i, "id"))],
    )
    L.obj(
        "migrate_ctx",
        [
            ("errs", "errs"),
            ("statements", ("list", "str")),
            ("table_sql_names", ("map", "str", "str")),
            ("version", "version"),
        ],
    )
    graphmigrate.declare(L)

    L.func(
        "node_table_new",
        "table",
        "node_table",
        lambda: [
            *copy_list(L, "constraint", L.g(e.v("arg"), "constraints"), "cs"),
            *copy_list(L, "index", L.g(e.v("arg"), "indices"), "is"),
            L.ret(
                L.new(
                    "node_table",
                    p("def", e.v("arg")),
                    p("table_id", L.g(e.v("arg"), "id")),
                    p("constraints", e.v("cs")),
                    p("indices", e.v("is")),
                )
            ),
        ],
    )
    L.func(
        "node_clone",
        "node",
        "node",
        lambda: [
            L.ret(
                L.match(
                    e.v("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.val(
                                *copy_list(L, "constraint", L.g(e.v("n"), "constraints"), "cs"),
                                *copy_list(L, "index", L.g(e.v("n"), "indices"), "is"),
                                L.var(
                                    "node",
                                    "table",
                                    L.new(
                                        "node_table",
                                        p("def", L.g(e.v("n"), "def")),
                                        p("table_id", L.g(e.v("n"), "table_id")),
                                        p("constraints", e.v("cs")),
                                        p("indices", e.v("is")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", L.var("node", "field", e.v("n"))),
                        ("index", L.var("node", "index", e.v("n"))),
                        ("constraint", L.var("node", "constraint", e.v("n"))),
                    ],
                )
            )
        ],
    )


def declare_to_migrate_nodes(L, fk_remote_keys):
    """`to_migrate_nodes`: the version's graph entries. `fk_remote_keys(L)`, if not None, yields the foreign key
    branch's statements collecting the keys the constraint additionally depends on into `rkeys` (stored as the
    node's `remote_keys`)."""
    e = L.e
    L.func(
        "to_migrate_nodes",
        "version",
        ("list", "gentry"),
        lambda: [
            e.let("out", L.new_list("gentry")),
            L.each(
                L.g(e.v("arg"), "tables"),
                "t",
                e.let("tid", L.g(e.v("t"), "id")),
                e.let("tkey", gid(L, GID_TABLE, e.v("tid"))),
                e.let("trf", L.g(e.v("t"), "renamed_from")),
                sorted_put(
                    L,
                    e.v("out"),
                    L.mk(
                        "gentry",
                        p("key", e.v("tkey")),
                        p("deps", L.new_list("str")),
                        p("body", L.var("node", "table", L.call("node_table_new", e.v("t")))),
                    ),
                    lambda x: e.fld(x, "key"),
                ),
                L.each(
                    L.g(e.v("t"), "fields"),
                    "f",
                    sorted_put(
                        L,
                        e.v("out"),
                        L.mk(
                            "gentry",
                            p("key", gid(L, GID_FIELD, e.v("tid"), L.g(e.v("f"), "key"))),
                            p("deps", L.new_list("str", e.v("tkey"))),
                            p(
                                "body",
                                L.var(
                                    "node",
                                    "field",
                                    L.mk(
                                        "node_field",
                                        p("def", e.v("f")),
                                        p("table_id", e.v("tid")),
                                        p("table_renamed_from", e.v("trf")),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: e.fld(x, "key"),
                    ),
                ),
                L.each(
                    L.g(e.v("t"), "indices"),
                    "ix",
                    e.let("deps", L.new_list("str", e.v("tkey"))),
                    e.let("old_ids", L.new_list("str")),
                    L.each(
                        L.g(e.v("ix"), "fields"),
                        "fk",
                        L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), e.v("fk"))),
                        L.push(e.v("old_ids"), old_field_id(L, e.v("t"), e.v("fk"))),
                    ),
                    sorted_put(
                        L,
                        e.v("out"),
                        L.mk(
                            "gentry",
                            p("key", gid(L, GID_INDEX, e.v("tid"), L.g(e.v("ix"), "id"))),
                            p("deps", e.v("deps")),
                            p(
                                "body",
                                L.var(
                                    "node",
                                    "index",
                                    L.mk(
                                        "node_index",
                                        p("def", e.v("ix")),
                                        p("table_id", e.v("tid")),
                                        p("table_renamed_from", e.v("trf")),
                                        p("fields_old_ids", e.v("old_ids")),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: e.fld(x, "key"),
                    ),
                ),
                L.each(
                    L.g(e.v("t"), "constraints"),
                    "c",
                    e.let("deps", L.new_list("str", e.v("tkey"))),
                    *([] if fk_remote_keys is None else [e.let("rkeys", L.new_list("str"))]),
                    e.let(
                        "old_type",
                        L.match(
                            L.g(e.v("c"), "type"),
                            "ct",
                            [
                                (
                                    "primary_key",
                                    L.val(
                                        e.let("old_ids", L.new_list("str")),
                                        L.each(
                                            e.fld(e.v("ct"), "fields"),
                                            "fk",
                                            L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), e.v("fk"))),
                                            L.push(e.v("old_ids"), old_field_id(L, e.v("t"), e.v("fk"))),
                                        ),
                                        L.var("ctype", "primary_key", L.mk("pk", p("fields", e.v("old_ids")))),
                                    ),
                                ),
                                (
                                    "foreign_key",
                                    L.val(
                                        e.let("rt_key", e.fld(e.v("ct"), "remote_table")),
                                        L.push(e.v("deps"), gid(L, GID_TABLE, e.v("rt_key"))),
                                        e.let(
                                            "remote",
                                            L.unwrap(
                                                find(
                                                    L,
                                                    L.g(e.v("arg"), "tables"),
                                                    lambda t: L.g(t, "id"),
                                                    e.v("rt_key"),
                                                    "table",
                                                ),
                                                "remote table missing",
                                            ),
                                        ),
                                        e.let("old_pairs", L.new_list(("tup", "str", "str"))),
                                        L.each(
                                            e.fld(e.v("ct"), "fields"),
                                            "pr",
                                            L.push(e.v("deps"), gid(L, GID_FIELD, e.v("tid"), L.at(e.v("pr"), 0))),
                                            L.push(e.v("deps"), gid(L, GID_FIELD, e.v("rt_key"), L.at(e.v("pr"), 1))),
                                            L.push(
                                                e.v("old_pairs"),
                                                e.tup(
                                                    old_field_id(L, e.v("t"), L.at(e.v("pr"), 0)),
                                                    old_field_id(L, e.v("remote"), L.at(e.v("pr"), 1)),
                                                ),
                                            ),
                                        ),
                                        *([] if fk_remote_keys is None else fk_remote_keys(L)),
                                        L.var(
                                            "ctype",
                                            "foreign_key",
                                            L.mk(
                                                "fk",
                                                p("fields", e.v("old_pairs")),
                                                p(
                                                    "remote_table",
                                                    L.opt_or(L.g(e.v("remote"), "renamed_from"), "rrf", e.v("rt_key")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ],
                        ),
                    ),
                    sorted_put(
                        L,
                        e.v("out"),
                        L.mk(
                            "gentry",
                            p("key", gid(L, GID_CONSTRAINT, e.v("tid"), L.g(e.v("c"), "id"))),
                            p("deps", e.v("deps")),
                            p(
                                "body",
                                L.var(
                                    "node",
                                    "constraint",
                                    L.mk(
                                        "node_constraint",
                                        p("def", e.v("c")),
                                        p("table_id", e.v("tid")),
                                        p("table_renamed_from", e.v("trf")),
                                        p("type_old_ids", e.v("old_type")),
                                        *([] if fk_remote_keys is None else [p("remote_keys", e.v("rkeys"))]),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: e.fld(x, "key"),
                    ),
                ),
            ),
            L.ret(e.v("out")),
        ],
    )
