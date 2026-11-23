"""Schema-part builders shared by the good-ormning dialects: graph ids, the `type` record family of sqlite and pg
(whose `Type` carries the `arr` flag) and its functions, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `<dialect>::types`, `<dialect>::schema` and
`<dialect>::graph`)."""

import functools

from ..eco_mb import entry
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
    builder = L.builder
    return L.match(
        a,
        "oa",
        [
            ("some", L.match(b, "ob", [("some", L.eq(builder.use("oa"), builder.use("ob"))), ("none", L.false())])),
            ("none", L.is_tag(b, ["none"])),
        ],
    )


def bool_text(L, x):
    return L.cond(x, L.s("true"), L.s("false"))


def mk_type(L, tag, custom=None, opt=False, arr=False):
    """A `Type` (sqlite, pg) of the prim `tag`."""
    return L.mk(
        "type",
        entry("arr", L.true() if arr else L.false()),
        entry("opt", L.true() if opt else L.false()),
        entry(
            "type",
            L.mk(
                "type_simple",
                entry("custom", custom if custom is not None else L.none("str")),
                entry("type", L.var("type_prim", tag)),
            ),
        ),
    )


def with_flag(L, src, flag, value):
    """The `Type` (sqlite, pg) `src` with its `flag` (`arr` or `opt`) set to `value`."""
    builder = L.builder
    fields = {"arr": builder.field(src, "arr"), "opt": builder.field(src, "opt")}
    fields[flag] = value
    return L.mk(
        "type", entry("arr", fields["arr"]), entry("opt", fields["opt"]), entry("type", builder.field(src, "type"))
    )


def check_open(L, version):
    return L.if_(L.g(version, "built"), L.panic("Version already built"))


def version_of(L, obj, x):
    if obj in ("table", "custom_type"):
        return L.g(x, "version")
    return L.g(L.g(x, "table"), "version")


def new_field(L, table, key, id_, type_):
    return L.new(
        "field",
        entry("table", table),
        entry("key", key),
        entry("id", id_),
        entry("renamed_from", L.none("str")),
        entry("type", type_),
    )


def field_keys(L, fields):
    builder = L.builder
    return [
        builder.let("keys", L.new_list("str")),
        L.each(fields, "f", L.push(builder.use("keys"), L.g(builder.use("f"), "key"))),
    ]


def put_constraint(L, id_of, type_):
    """`table_*` constraint body tail: the constraint `id_of()` (made after the table expr) of the table `arg.0`, put
    in its constraints."""
    builder = L.builder
    return [
        builder.let(
            "c",
            L.new(
                "constraint",
                entry("table", L.a(0)),
                entry("id", id_of()),
                entry("renamed_from", L.none("str")),
                entry("type", type_),
            ),
        ),
        sorted_put(L, L.g(L.a(0), "constraints"), builder.use("c"), lambda c: L.g(c, "id")),
        L.ret(builder.use("c")),
    ]


def copy_list(L, spec, src, name):
    builder = L.builder
    return [
        builder.let(name, L.new_list(spec)),
        L.each(src, name + "_x", L.push(builder.use(name), builder.use(name + "_x"))),
    ]


def old_field_id(L, table, fkey):
    """The pre-rename key of the field `fkey` of `table`."""
    f = L.unwrap(find(L, L.g(table, "fields"), lambda f: L.g(f, "key"), fkey, "field"), "field missing")
    return L.opt_or(L.g(f, "renamed_from"), "ofr", fkey)


def declare_types(L, prims, prim_debug, sql_type, user_prims, user_prim_tag, declare_prim_rules):
    """The `Type` (sqlite, pg) family: `prims` the prim tags, `prim_debug`/`sql_type` their Debug names and SQL types,
    `user_prims` the `type_<x>`/`field_<x>` constructors (`user_prim_tag` renaming some), `declare_prim_rules(L)` (or
    None) the dialect's prim functions declared after `to_sql_type`."""
    builder = L.builder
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
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(prim_debug[t])) for t in prims]))],
    )
    L.func(
        "to_sql_type",
        "type_prim",
        "str",
        lambda: [L.ret(L.match(builder.use("arg"), "_", [(t, L.s(sql_type[t])) for t in prims]))],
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
                    L.eq(builder.field(L.a(0), "arr"), builder.field(L.a(1), "arr")),
                    L.eq(builder.field(L.a(0), "opt"), builder.field(L.a(1), "opt")),
                    L.call(
                        "opt_str_eq",
                        builder.tuple(builder.field(L.a(0), "type", "custom"), builder.field(L.a(1), "type", "custom")),
                    ),
                    L.call(
                        "prim_eq",
                        builder.tuple(builder.field(L.a(0), "type", "type"), builder.field(L.a(1), "type", "type")),
                    ),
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
                        [("some", L.cat("Some(", L.call("str_debug", builder.use("c")), ")")), ("none", L.s("None"))],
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
                L.ret(L.mk("field_type", entry("migration_default", L.none("expr")), entry("type", mk_type(L, tag))))
            ],
        )

    L.with_flag = functools.partial(with_flag, L)
    L.func("type_opt", "type", "type", lambda: [L.ret(with_flag(L, builder.use("arg"), "opt", L.true()))])
    L.func("type_arr", "type", "type", lambda: [L.ret(with_flag(L, builder.use("arg"), "arr", L.true()))])
    L.func(
        "field_opt",
        "field_type",
        "field_type",
        lambda: [
            L.ret(
                L.mk(
                    "field_type",
                    entry("migration_default", L.arg("migration_default")),
                    entry("type", with_flag(L, L.arg("type"), "opt", L.true())),
                )
            )
        ],
    )
    L.func(
        "field_migrate_fill",
        ("tup", "field_type", "expr"),
        "field_type",
        lambda: [
            L.ret(
                L.mk(
                    "field_type",
                    entry("migration_default", L.some("expr", L.a(1))),
                    entry("type", builder.field(L.a(0), "type")),
                )
            )
        ],
    )


def declare_versions(L):
    """The version builder up to `table_field`."""
    builder = L.builder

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
                    entry("tables", L.new_list("table")),
                    entry("custom_types", L.new_list("custom_type")),
                    entry("built", L.false()),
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
            builder.let(
                "t",
                L.new(
                    "table",
                    entry("version", L.a(0)),
                    entry("id", L.a(1)),
                    entry("renamed_from", L.none("str")),
                    entry("fields", L.new_list("field")),
                    entry("indices", L.new_list("index")),
                    entry("constraints", L.new_list("constraint")),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "tables"), builder.use("t"), lambda t: L.g(t, "id")),
            L.ret(builder.use("t")),
        ],
    )
    L.func(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(L, L.a(0)),
            builder.let(
                "c",
                L.new(
                    "custom_type",
                    entry("version", L.a(0)),
                    entry("id", L.a(1)),
                    entry("renamed_from", L.none("str")),
                    entry("custom", L.a(2)),
                    entry("base", L.a(3)),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "custom_types"), builder.use("c"), lambda c: L.g(c, "id")),
            L.ret(builder.use("c")),
        ],
    )
    L.method("version", "seal", "()", None, lambda: [builder.module_builder.set(L.inner("built"), L.true())])
    L.func(
        "version_build", "version", None, lambda: [check_open(L, builder.use("arg")), L.m(builder.use("arg"), "seal")]
    )
    for obj in ["table", "field", "index", "constraint", "custom_type"]:
        L.method(
            obj,
            "set_renamed_from",
            "str",
            None,
            lambda: [builder.module_builder.set(L.inner("renamed_from"), L.some("str", builder.use("arg")))],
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
            builder.let("base", L.g(builder.use("arg"), "base")),
            L.ret(
                L.mk(
                    "field_type",
                    entry("migration_default", L.none("expr")),
                    entry(
                        "type",
                        L.mk(
                            "type",
                            entry("arr", builder.field(builder.use("base"), "arr")),
                            entry("opt", builder.field(builder.use("base"), "opt")),
                            entry(
                                "type",
                                L.mk(
                                    "type_simple",
                                    entry("custom", L.some("str", L.g(builder.use("arg"), "custom"))),
                                    entry("type", builder.field(builder.use("base"), "type", "type")),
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
            builder.let("f", new_field(L, L.a(0), L.a(1), L.a(1), L.a(2))),
            sorted_put(L, L.g(L.a(0), "fields"), builder.use("f"), lambda f: L.g(f, "key")),
            L.ret(builder.use("f")),
        ],
    )


def declare_nodes(L, node_constraint_extra):
    """Indices, constraints and the migration graph node types; `node_constraint_extra` the dialect's additional
    `node_constraint` fields."""
    builder = L.builder
    for name, unique in [("index", False), ("unique_index", True)]:
        L.func(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(L, L.g(L.a(0), "version")),
                *field_keys(L, L.a(2)),
                builder.let(
                    "i",
                    L.new(
                        "index",
                        entry("table", L.a(0)),
                        entry("id", L.a(1)),
                        entry("renamed_from", L.none("str")),
                        entry("fields", builder.use("keys")),
                        entry("unique", L.true() if unique else L.false()),
                    ),
                ),
                sorted_put(L, L.g(L.a(0), "indices"), builder.use("i"), lambda i: L.g(i, "id")),
                L.ret(builder.use("i")),
            ],
        )

    L.func(
        "table_primary_key",
        ("tup", "table", "str", ("list", "field")),
        "constraint",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            *field_keys(L, L.a(2)),
            *put_constraint(
                L, lambda: L.a(1), L.var("ctype", "primary_key", L.mk("pk", entry("fields", builder.use("keys"))))
            ),
        ],
    )
    L.func(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            builder.let("remote", L.g(L.g(L.at(L.get(L.a(2), L.int_(0)), 1), "table"), "id")),
            builder.let("pairs", L.new_list(("tup", "str", "str"))),
            L.each(
                L.a(2),
                "pr",
                L.push(
                    builder.use("pairs"),
                    builder.tuple(L.g(L.at(builder.use("pr"), 0), "key"), L.g(L.at(builder.use("pr"), 1), "key")),
                ),
            ),
            *put_constraint(
                L,
                lambda: L.a(1),
                L.var(
                    "ctype",
                    "foreign_key",
                    L.mk("fk", entry("fields", builder.use("pairs")), entry("remote_table", builder.use("remote"))),
                ),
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
        lambda: [sorted_put(L, L.inner("constraints"), builder.use("arg"), lambda c: L.g(c, "id"))],
    )
    L.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [sorted_put(L, L.inner("indices"), builder.use("arg"), lambda i: L.g(i, "id"))],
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
            *copy_list(L, "constraint", L.g(builder.use("arg"), "constraints"), "cs"),
            *copy_list(L, "index", L.g(builder.use("arg"), "indices"), "is"),
            L.ret(
                L.new(
                    "node_table",
                    entry("def", builder.use("arg")),
                    entry("table_id", L.g(builder.use("arg"), "id")),
                    entry("constraints", builder.use("cs")),
                    entry("indices", builder.use("is")),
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
                    builder.use("arg"),
                    "n",
                    [
                        (
                            "table",
                            L.val(
                                *copy_list(L, "constraint", L.g(builder.use("n"), "constraints"), "cs"),
                                *copy_list(L, "index", L.g(builder.use("n"), "indices"), "is"),
                                L.var(
                                    "node",
                                    "table",
                                    L.new(
                                        "node_table",
                                        entry("def", L.g(builder.use("n"), "def")),
                                        entry("table_id", L.g(builder.use("n"), "table_id")),
                                        entry("constraints", builder.use("cs")),
                                        entry("indices", builder.use("is")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", L.var("node", "field", builder.use("n"))),
                        ("index", L.var("node", "index", builder.use("n"))),
                        ("constraint", L.var("node", "constraint", builder.use("n"))),
                    ],
                )
            )
        ],
    )


def declare_to_migrate_nodes(L, fk_remote_keys):
    """`to_migrate_nodes`: the version's graph entries. `fk_remote_keys(L)`, if not None, yields the foreign key
    branch's statements collecting the keys the constraint additionally depends on into `rkeys` (stored as the
    node's `remote_keys`)."""
    builder = L.builder
    L.func(
        "to_migrate_nodes",
        "version",
        ("list", "gentry"),
        lambda: [
            builder.let("out", L.new_list("gentry")),
            L.each(
                L.g(builder.use("arg"), "tables"),
                "t",
                builder.let("tid", L.g(builder.use("t"), "id")),
                builder.let("tkey", gid(L, GID_TABLE, builder.use("tid"))),
                builder.let("trf", L.g(builder.use("t"), "renamed_from")),
                sorted_put(
                    L,
                    builder.use("out"),
                    L.mk(
                        "gentry",
                        entry("key", builder.use("tkey")),
                        entry("deps", L.new_list("str")),
                        entry("body", L.var("node", "table", L.call("node_table_new", builder.use("t")))),
                    ),
                    lambda x: builder.field(x, "key"),
                ),
                L.each(
                    L.g(builder.use("t"), "fields"),
                    "f",
                    sorted_put(
                        L,
                        builder.use("out"),
                        L.mk(
                            "gentry",
                            entry("key", gid(L, GID_FIELD, builder.use("tid"), L.g(builder.use("f"), "key"))),
                            entry("deps", L.new_list("str", builder.use("tkey"))),
                            entry(
                                "body",
                                L.var(
                                    "node",
                                    "field",
                                    L.mk(
                                        "node_field",
                                        entry("def", builder.use("f")),
                                        entry("table_id", builder.use("tid")),
                                        entry("table_renamed_from", builder.use("trf")),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: builder.field(x, "key"),
                    ),
                ),
                L.each(
                    L.g(builder.use("t"), "indices"),
                    "ix",
                    builder.let("deps", L.new_list("str", builder.use("tkey"))),
                    builder.let("old_ids", L.new_list("str")),
                    L.each(
                        L.g(builder.use("ix"), "fields"),
                        "fk",
                        L.push(builder.use("deps"), gid(L, GID_FIELD, builder.use("tid"), builder.use("fk"))),
                        L.push(builder.use("old_ids"), old_field_id(L, builder.use("t"), builder.use("fk"))),
                    ),
                    sorted_put(
                        L,
                        builder.use("out"),
                        L.mk(
                            "gentry",
                            entry("key", gid(L, GID_INDEX, builder.use("tid"), L.g(builder.use("ix"), "id"))),
                            entry("deps", builder.use("deps")),
                            entry(
                                "body",
                                L.var(
                                    "node",
                                    "index",
                                    L.mk(
                                        "node_index",
                                        entry("def", builder.use("ix")),
                                        entry("table_id", builder.use("tid")),
                                        entry("table_renamed_from", builder.use("trf")),
                                        entry("fields_old_ids", builder.use("old_ids")),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: builder.field(x, "key"),
                    ),
                ),
                L.each(
                    L.g(builder.use("t"), "constraints"),
                    "c",
                    builder.let("deps", L.new_list("str", builder.use("tkey"))),
                    *([] if fk_remote_keys is None else [builder.let("rkeys", L.new_list("str"))]),
                    builder.let(
                        "old_type",
                        L.match(
                            L.g(builder.use("c"), "type"),
                            "ct",
                            [
                                (
                                    "primary_key",
                                    L.val(
                                        builder.let("old_ids", L.new_list("str")),
                                        L.each(
                                            builder.field(builder.use("ct"), "fields"),
                                            "fk",
                                            L.push(
                                                builder.use("deps"),
                                                gid(L, GID_FIELD, builder.use("tid"), builder.use("fk")),
                                            ),
                                            L.push(
                                                builder.use("old_ids"),
                                                old_field_id(L, builder.use("t"), builder.use("fk")),
                                            ),
                                        ),
                                        L.var(
                                            "ctype", "primary_key", L.mk("pk", entry("fields", builder.use("old_ids")))
                                        ),
                                    ),
                                ),
                                (
                                    "foreign_key",
                                    L.val(
                                        builder.let("rt_key", builder.field(builder.use("ct"), "remote_table")),
                                        L.push(builder.use("deps"), gid(L, GID_TABLE, builder.use("rt_key"))),
                                        builder.let(
                                            "remote",
                                            L.unwrap(
                                                find(
                                                    L,
                                                    L.g(builder.use("arg"), "tables"),
                                                    lambda t: L.g(t, "id"),
                                                    builder.use("rt_key"),
                                                    "table",
                                                ),
                                                "remote table missing",
                                            ),
                                        ),
                                        builder.let("old_pairs", L.new_list(("tup", "str", "str"))),
                                        L.each(
                                            builder.field(builder.use("ct"), "fields"),
                                            "pr",
                                            L.push(
                                                builder.use("deps"),
                                                gid(L, GID_FIELD, builder.use("tid"), L.at(builder.use("pr"), 0)),
                                            ),
                                            L.push(
                                                builder.use("deps"),
                                                gid(L, GID_FIELD, builder.use("rt_key"), L.at(builder.use("pr"), 1)),
                                            ),
                                            L.push(
                                                builder.use("old_pairs"),
                                                builder.tuple(
                                                    old_field_id(L, builder.use("t"), L.at(builder.use("pr"), 0)),
                                                    old_field_id(L, builder.use("remote"), L.at(builder.use("pr"), 1)),
                                                ),
                                            ),
                                        ),
                                        *([] if fk_remote_keys is None else fk_remote_keys(L)),
                                        L.var(
                                            "ctype",
                                            "foreign_key",
                                            L.mk(
                                                "fk",
                                                entry("fields", builder.use("old_pairs")),
                                                entry(
                                                    "remote_table",
                                                    L.opt_or(
                                                        L.g(builder.use("remote"), "renamed_from"),
                                                        "rrf",
                                                        builder.use("rt_key"),
                                                    ),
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
                        builder.use("out"),
                        L.mk(
                            "gentry",
                            entry("key", gid(L, GID_CONSTRAINT, builder.use("tid"), L.g(builder.use("c"), "id"))),
                            entry("deps", builder.use("deps")),
                            entry(
                                "body",
                                L.var(
                                    "node",
                                    "constraint",
                                    L.mk(
                                        "node_constraint",
                                        entry("def", builder.use("c")),
                                        entry("table_id", builder.use("tid")),
                                        entry("table_renamed_from", builder.use("trf")),
                                        entry("type_old_ids", builder.use("old_type")),
                                        *(
                                            []
                                            if fk_remote_keys is None
                                            else [entry("remote_keys", builder.use("rkeys"))]
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        lambda x: builder.field(x, "key"),
                    ),
                ),
            ),
            L.ret(builder.use("out")),
        ],
    )
