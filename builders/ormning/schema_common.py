"""Schema-part builders shared by the good-ormning dialects: graph ids, the `type` record family of sqlite and pg
(whose `Type` carries the `arr` flag) and its functions, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `<dialect>::types`, `<dialect>::schema` and
`<dialect>::graph`)."""

import functools

from ..source_builder import entry
from . import graph_migrate
from .common import contains, find, sorted_put

GRAPH_ID_CONSTRAINT = "0"
GRAPH_ID_FIELD = "1"
GRAPH_ID_INDEX = "2"
GRAPH_ID_TABLE = "3"
SEPARATOR = "\x01"


def graph_id(library, kind, *parts):
    """A graph id's sortable key: the crate's GraphId variant order, then its strings."""
    out = [kind]
    for i, part in enumerate(parts):
        if i > 0:
            out.append(SEPARATOR)
        out.append(part)
    return library.concatenate(*out)


def option_string_equal(library, left, right):
    builder = library.builder
    return library.match(
        left,
        "left_value",
        [
            (
                "some",
                library.match(
                    right,
                    "right_value",
                    [
                        ("some", library.equal(builder.use("left_value"), builder.use("right_value"))),
                        ("none", library.false()),
                    ],
                ),
            ),
            ("none", library.is_tag(right, ["none"])),
        ],
    )


def boolean_text(library, value):
    return library.if_value(value, library.string("true"), library.string("false"))


def make_type(library, tag, custom=None, optional=False, array=False):
    """A `Type` (sqlite, pg) of the prim `tag`."""
    return library.make_record(
        "type",
        entry("arr", library.true() if array else library.false()),
        entry("opt", library.true() if optional else library.false()),
        entry(
            "type",
            library.make_record(
                "type_simple",
                entry("custom", custom if custom is not None else library.none("str")),
                entry("type", library.variant("type_prim", tag)),
            ),
        ),
    )


def with_flag(library, source, flag, value):
    """The `Type` (sqlite, pg) `source` with its `flag` (`arr` or `opt`) set to `value`."""
    builder = library.builder
    fields = {"arr": builder.field(source, "arr"), "opt": builder.field(source, "opt")}
    fields[flag] = value
    return library.make_record(
        "type", entry("arr", fields["arr"]), entry("opt", fields["opt"]), entry("type", builder.field(source, "type"))
    )


def check_open(library, version):
    return library.if_(library.accessor(version, "built"), library.panic("Version already built"))


def version_of(library, object_name, value):
    if object_name in ("table", "custom_type"):
        return library.accessor(value, "version")
    return library.accessor(library.accessor(value, "table"), "version")


def new_field(library, table, key, id_, type_):
    return library.new(
        "field",
        entry("table", table),
        entry("key", key),
        entry("id", id_),
        entry("renamed_from", library.none("str")),
        entry("type", type_),
    )


def field_keys(library, fields):
    builder = library.builder
    return [
        builder.let("keys", library.new_list("str")),
        library.each(fields, "field", library.push(builder.use("keys"), library.accessor(builder.use("field"), "key"))),
    ]


def put_constraint(library, id_of, type_):
    """`table_*` constraint body tail: the constraint `id_of()` (made after the table expr) of the table `arg.0`, put
    in its constraints."""
    builder = library.builder
    return [
        builder.let(
            "constraint",
            library.new(
                "constraint",
                entry("table", library.argument_element(0)),
                entry("id", id_of()),
                entry("renamed_from", library.none("str")),
                entry("type", type_),
            ),
        ),
        sorted_put(
            library,
            library.accessor(library.argument_element(0), "constraints"),
            builder.use("constraint"),
            lambda constraint: library.accessor(constraint, "id"),
        ),
        library.return_value(builder.use("constraint")),
    ]


def copy_list(library, spec, source, name):
    builder = library.builder
    return [
        builder.let(name, library.new_list(spec)),
        library.each(source, name + "_element", library.push(builder.use(name), builder.use(name + "_element"))),
    ]


def old_field_id(library, table, field_key):
    """The pre-rename key of the field `field_key` of `table`."""
    field = library.unwrap(
        find(
            library, library.accessor(table, "fields"), lambda field: library.accessor(field, "key"), field_key, "field"
        ),
        "field missing",
    )
    return library.option_or(library.accessor(field, "renamed_from"), "renamed_from", field_key)


def declare_types(
    library, primitives, primitive_debug, sql_type, user_primitives, user_primitive_tag, declare_primitive_rules
):
    """The `Type` (sqlite, pg) family: `primitives` the prim tags, `primitive_debug`/`sql_type` their Debug names and
    SQL types, `user_primitives` the `type_<x>`/`field_<x>` constructors (`user_primitive_tag` renaming some),
    `declare_primitive_rules(library)` (or None) the dialect's prim functions declared after `to_sql_type`."""
    builder = library.builder
    library.enum("type_prim", primitives)
    library.record("type_simple", [("custom", ("opt", "str")), ("type", "type_prim")])
    library.record("type", [("arr", "bool"), ("opt", "bool"), ("type", "type_simple")])
    library.record("field_type", [("migration_default", ("opt", "expr")), ("type", "type")])

    # ---- types

    library.function(
        "primitive_equal",
        ("tup", "type_prim", "type_prim"),
        "bool",
        lambda: [
            library.return_value(
                library.match(
                    library.argument_element(0),
                    "_",
                    [(tag, library.is_tag(library.argument_element(1), [tag])) for tag in primitives],
                )
            )
        ],
    )
    library.function(
        "primitive_debug",
        "type_prim",
        "str",
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"), "_", [(tag, library.string(primitive_debug[tag])) for tag in primitives]
                )
            )
        ],
    )
    library.function(
        "to_sql_type",
        "type_prim",
        "str",
        lambda: [
            library.return_value(
                library.match(builder.use("arg"), "_", [(tag, library.string(sql_type[tag])) for tag in primitives])
            )
        ],
    )
    if declare_primitive_rules is not None:
        declare_primitive_rules(library)

    library.function(
        "option_string_equal",
        ("tup", ("opt", "str"), ("opt", "str")),
        "bool",
        lambda: [
            library.return_value(option_string_equal(library, library.argument_element(0), library.argument_element(1)))
        ],
    )
    library.function(
        "type_equal",
        ("tup", "type", "type"),
        "bool",
        lambda: [
            library.return_value(
                library.and_(
                    library.equal(
                        builder.field(library.argument_element(0), "arr"),
                        builder.field(library.argument_element(1), "arr"),
                    ),
                    library.equal(
                        builder.field(library.argument_element(0), "opt"),
                        builder.field(library.argument_element(1), "opt"),
                    ),
                    library.call(
                        "option_string_equal",
                        builder.tuple(
                            builder.field(library.argument_element(0), "type", "custom"),
                            builder.field(library.argument_element(1), "type", "custom"),
                        ),
                    ),
                    library.call(
                        "primitive_equal",
                        builder.tuple(
                            builder.field(library.argument_element(0), "type", "type"),
                            builder.field(library.argument_element(1), "type", "type"),
                        ),
                    ),
                )
            )
        ],
    )

    library.function(
        "type_debug",
        "type",
        "str",
        lambda: [
            library.return_value(
                library.concatenate(
                    "Type { arr: ",
                    boolean_text(library, library.arg("arr")),
                    ", opt: ",
                    boolean_text(library, library.arg("opt")),
                    ", type_: SimpleType { custom: ",
                    library.match(
                        library.arg("type", "custom"),
                        "custom",
                        [
                            (
                                "some",
                                library.concatenate("Some(", library.call("string_debug", builder.use("custom")), ")"),
                            ),
                            ("none", library.string("None")),
                        ],
                    ),
                    ", type_: ",
                    library.call("primitive_debug", library.arg("type", "type")),
                    " } }",
                )
            )
        ],
    )

    library.make_type = functools.partial(make_type, library)
    for name in user_primitives:
        tag = user_primitive_tag.get(name, name)
        library.function("type_" + name, "()", "type", lambda tag=tag: [library.return_value(make_type(library, tag))])
        library.function(
            "field_" + name,
            "()",
            "field_type",
            lambda tag=tag: [
                library.return_value(
                    library.make_record(
                        "field_type",
                        entry("migration_default", library.none("expr")),
                        entry("type", make_type(library, tag)),
                    )
                )
            ],
        )

    library.with_flag = functools.partial(with_flag, library)
    library.function(
        "type_opt",
        "type",
        "type",
        lambda: [library.return_value(with_flag(library, builder.use("arg"), "opt", library.true()))],
    )
    library.function(
        "type_arr",
        "type",
        "type",
        lambda: [library.return_value(with_flag(library, builder.use("arg"), "arr", library.true()))],
    )
    library.function(
        "field_opt",
        "field_type",
        "field_type",
        lambda: [
            library.return_value(
                library.make_record(
                    "field_type",
                    entry("migration_default", library.arg("migration_default")),
                    entry("type", with_flag(library, library.arg("type"), "opt", library.true())),
                )
            )
        ],
    )
    library.function(
        "field_migrate_fill",
        ("tup", "field_type", "expr"),
        "field_type",
        lambda: [
            library.return_value(
                library.make_record(
                    "field_type",
                    entry("migration_default", library.some("expr", library.argument_element(1))),
                    entry("type", builder.field(library.argument_element(0), "type")),
                )
            )
        ],
    )


def declare_versions(library):
    """The version builder up to `table_field`."""
    builder = library.builder

    library.record("primary_key", [("fields", ("list", "str"))])
    library.record("foreign_key", [("fields", ("list", ("tup", "str", "str"))), ("remote_table", "str")])
    library.union("constraint_type", [("foreign_key", "foreign_key"), ("primary_key", "primary_key")])
    library.object(
        "version",
        [("tables", ("list", "table")), ("custom_types", ("list", "custom_type")), ("built", "bool")],
        getters=["tables", "custom_types", "built"],
    )
    library.object(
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
    library.object(
        "field",
        [("table", "table"), ("key", "str"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "field_type")],
    )
    library.object(
        "index",
        [
            ("table", "table"),
            ("id", "str"),
            ("renamed_from", ("opt", "str")),
            ("fields", ("list", "str")),
            ("unique", "bool"),
        ],
    )
    library.object(
        "constraint", [("table", "table"), ("id", "str"), ("renamed_from", ("opt", "str")), ("type", "constraint_type")]
    )
    library.object(
        "custom_type",
        [("version", "version"), ("id", "str"), ("renamed_from", ("opt", "str")), ("custom", "str"), ("base", "type")],
    )

    library.function(
        "version_new",
        "()",
        "version",
        lambda: [
            library.return_value(
                library.new(
                    "version",
                    entry("tables", library.new_list("table")),
                    entry("custom_types", library.new_list("custom_type")),
                    entry("built", library.false()),
                )
            )
        ],
    )
    # A table needs its version: tables are made by a function over the version object.
    library.function(
        "version_table",
        ("tup", "version", "str"),
        "table",
        lambda: [
            check_open(library, library.argument_element(0)),
            library.if_(
                contains(
                    library,
                    library.accessor(library.argument_element(0), "tables"),
                    lambda table: library.accessor(table, "id"),
                    library.argument_element(1),
                ),
                library.panic("Table ", library.argument_element(1), " already exists"),
            ),
            builder.let(
                "table",
                library.new(
                    "table",
                    entry("version", library.argument_element(0)),
                    entry("id", library.argument_element(1)),
                    entry("renamed_from", library.none("str")),
                    entry("fields", library.new_list("field")),
                    entry("indices", library.new_list("index")),
                    entry("constraints", library.new_list("constraint")),
                ),
            ),
            sorted_put(
                library,
                library.accessor(library.argument_element(0), "tables"),
                builder.use("table"),
                lambda table: library.accessor(table, "id"),
            ),
            library.return_value(builder.use("table")),
        ],
    )
    library.function(
        "version_custom_type",
        ("tup", "version", "str", "str", "type"),
        "custom_type",
        lambda: [
            check_open(library, library.argument_element(0)),
            builder.let(
                "custom_type",
                library.new(
                    "custom_type",
                    entry("version", library.argument_element(0)),
                    entry("id", library.argument_element(1)),
                    entry("renamed_from", library.none("str")),
                    entry("custom", library.argument_element(2)),
                    entry("base", library.argument_element(3)),
                ),
            ),
            sorted_put(
                library,
                library.accessor(library.argument_element(0), "custom_types"),
                builder.use("custom_type"),
                lambda custom_type: library.accessor(custom_type, "id"),
            ),
            library.return_value(builder.use("custom_type")),
        ],
    )
    library.method(
        "version", "seal", "()", None, lambda: [builder.module_builder.set(library.inner("built"), library.true())]
    )
    library.function(
        "version_build",
        "version",
        None,
        lambda: [check_open(library, builder.use("arg")), library.call_method(builder.use("arg"), "seal")],
    )
    for object_name in ["table", "field", "index", "constraint", "custom_type"]:
        library.method(
            object_name,
            "set_renamed_from",
            "str",
            None,
            lambda: [
                builder.module_builder.set(library.inner("renamed_from"), library.some("str", builder.use("arg")))
            ],
        )

    for object_name in ["table", "field", "index", "constraint", "custom_type"]:
        library.function(
            object_name + "_renamed_from",
            ("tup", object_name, "str"),
            None,
            lambda object_name=object_name: [
                check_open(library, version_of(library, object_name, library.argument_element(0))),
                library.call_method(library.argument_element(0), "set_renamed_from", library.argument_element(1)),
            ],
        )
    library.function(
        "custom_type_field_type",
        "custom_type",
        "field_type",
        lambda: [
            builder.let("base", library.accessor(builder.use("arg"), "base")),
            library.return_value(
                library.make_record(
                    "field_type",
                    entry("migration_default", library.none("expr")),
                    entry(
                        "type",
                        library.make_record(
                            "type",
                            entry("arr", builder.field(builder.use("base"), "arr")),
                            entry("opt", builder.field(builder.use("base"), "opt")),
                            entry(
                                "type",
                                library.make_record(
                                    "type_simple",
                                    entry(
                                        "custom", library.some("str", library.accessor(builder.use("arg"), "custom"))
                                    ),
                                    entry("type", builder.field(builder.use("base"), "type", "type")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ],
    )

    library.function(
        "table_field",
        ("tup", "table", "str", "field_type"),
        "field",
        lambda: [
            check_open(library, library.accessor(library.argument_element(0), "version")),
            library.if_(
                contains(
                    library,
                    library.accessor(library.argument_element(0), "fields"),
                    lambda field: library.accessor(field, "key"),
                    library.argument_element(1),
                ),
                library.panic(
                    "Field ",
                    library.argument_element(1),
                    " already exists on table ",
                    library.accessor(library.argument_element(0), "id"),
                ),
            ),
            builder.let(
                "field",
                new_field(
                    library,
                    library.argument_element(0),
                    library.argument_element(1),
                    library.argument_element(1),
                    library.argument_element(2),
                ),
            ),
            sorted_put(
                library,
                library.accessor(library.argument_element(0), "fields"),
                builder.use("field"),
                lambda field: library.accessor(field, "key"),
            ),
            library.return_value(builder.use("field")),
        ],
    )


def declare_nodes(library, node_constraint_extra):
    """Indices, constraints and the migration graph node types; `node_constraint_extra` the dialect's additional
    `node_constraint` fields."""
    builder = library.builder
    for name, unique in [("index", False), ("unique_index", True)]:
        library.function(
            "table_" + name,
            ("tup", "table", "str", ("list", "field")),
            "index",
            lambda unique=unique: [
                check_open(library, library.accessor(library.argument_element(0), "version")),
                *field_keys(library, library.argument_element(2)),
                builder.let(
                    "index",
                    library.new(
                        "index",
                        entry("table", library.argument_element(0)),
                        entry("id", library.argument_element(1)),
                        entry("renamed_from", library.none("str")),
                        entry("fields", builder.use("keys")),
                        entry("unique", library.true() if unique else library.false()),
                    ),
                ),
                sorted_put(
                    library,
                    library.accessor(library.argument_element(0), "indices"),
                    builder.use("index"),
                    lambda i: library.accessor(i, "id"),
                ),
                library.return_value(builder.use("index")),
            ],
        )

    library.function(
        "table_primary_key",
        ("tup", "table", "str", ("list", "field")),
        "constraint",
        lambda: [
            check_open(library, library.accessor(library.argument_element(0), "version")),
            *field_keys(library, library.argument_element(2)),
            *put_constraint(
                library,
                lambda: library.argument_element(1),
                library.variant(
                    "constraint_type",
                    "primary_key",
                    library.make_record("primary_key", entry("fields", builder.use("keys"))),
                ),
            ),
        ],
    )
    library.function(
        "table_foreign_key",
        ("tup", "table", "str", ("list", ("tup", "field", "field"))),
        "constraint",
        lambda: [
            check_open(library, library.accessor(library.argument_element(0), "version")),
            builder.let(
                "remote",
                library.accessor(
                    library.accessor(
                        library.tuple_element(library.get(library.argument_element(2), library.int_(0)), 1), "table"
                    ),
                    "id",
                ),
            ),
            builder.let("pairs", library.new_list(("tup", "str", "str"))),
            library.each(
                library.argument_element(2),
                "pair",
                library.push(
                    builder.use("pairs"),
                    builder.tuple(
                        library.accessor(library.tuple_element(builder.use("pair"), 0), "key"),
                        library.accessor(library.tuple_element(builder.use("pair"), 1), "key"),
                    ),
                ),
            ),
            *put_constraint(
                library,
                lambda: library.argument_element(1),
                library.variant(
                    "constraint_type",
                    "foreign_key",
                    library.make_record(
                        "foreign_key",
                        entry("fields", builder.use("pairs")),
                        entry("remote_table", builder.use("remote")),
                    ),
                ),
            ),
        ],
    )

    # ---- migration nodes

    library.object(
        "node_table",
        [
            ("def", "table"),
            ("table_id", "str"),
            ("constraints", ("list", "constraint")),
            ("indices", ("list", "index")),
        ],
    )
    library.record("node_field", [("def", "field"), ("table_id", "str"), ("table_renamed_from", ("opt", "str"))])
    library.record(
        "node_index",
        [
            ("def", "index"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("fields_old_ids", ("list", "str")),
        ],
    )
    library.record(
        "node_constraint",
        [
            ("def", "constraint"),
            ("table_id", "str"),
            ("table_renamed_from", ("opt", "str")),
            ("type_old_ids", "constraint_type"),
            *node_constraint_extra,
        ],
    )
    library.union(
        "node",
        [("constraint", "node_constraint"), ("field", "node_field"), ("index", "node_index"), ("table", "node_table")],
    )
    library.method(
        "node_table",
        "put_constraint",
        "constraint",
        None,
        lambda: [
            sorted_put(
                library,
                library.inner("constraints"),
                builder.use("arg"),
                lambda constraint: library.accessor(constraint, "id"),
            )
        ],
    )
    library.method(
        "node_table",
        "put_index",
        "index",
        None,
        lambda: [
            sorted_put(library, library.inner("indices"), builder.use("arg"), lambda i: library.accessor(i, "id"))
        ],
    )
    library.object(
        "migrate_context",
        [
            ("errs", "errs"),
            ("statements", ("list", "str")),
            ("table_sql_names", ("map", "str", "str")),
            ("version", "version"),
        ],
    )
    graph_migrate.declare(library)

    library.function(
        "node_table_new",
        "table",
        "node_table",
        lambda: [
            *copy_list(library, "constraint", library.accessor(builder.use("arg"), "constraints"), "constraints"),
            *copy_list(library, "index", library.accessor(builder.use("arg"), "indices"), "indices"),
            library.return_value(
                library.new(
                    "node_table",
                    entry("def", builder.use("arg")),
                    entry("table_id", library.accessor(builder.use("arg"), "id")),
                    entry("constraints", builder.use("constraints")),
                    entry("indices", builder.use("indices")),
                )
            ),
        ],
    )
    library.function(
        "node_clone",
        "node",
        "node",
        lambda: [
            library.return_value(
                library.match(
                    builder.use("arg"),
                    "node",
                    [
                        (
                            "table",
                            library.block_value(
                                *copy_list(
                                    library,
                                    "constraint",
                                    library.accessor(builder.use("node"), "constraints"),
                                    "constraints",
                                ),
                                *copy_list(
                                    library, "index", library.accessor(builder.use("node"), "indices"), "indices"
                                ),
                                library.variant(
                                    "node",
                                    "table",
                                    library.new(
                                        "node_table",
                                        entry("def", library.accessor(builder.use("node"), "def")),
                                        entry("table_id", library.accessor(builder.use("node"), "table_id")),
                                        entry("constraints", builder.use("constraints")),
                                        entry("indices", builder.use("indices")),
                                    ),
                                ),
                            ),
                        ),
                        ("field", library.variant("node", "field", builder.use("node"))),
                        ("index", library.variant("node", "index", builder.use("node"))),
                        ("constraint", library.variant("node", "constraint", builder.use("node"))),
                    ],
                )
            )
        ],
    )


def declare_to_migrate_nodes(library, foreign_key_remote_keys):
    """`to_migrate_nodes`: the version's graph entries. `foreign_key_remote_keys(library)`, if not None, yields the
    foreign key branch's statements collecting the keys the constraint additionally depends on into `remote_keys`
    (stored as the node's `remote_keys`)."""
    builder = library.builder
    library.function(
        "to_migrate_nodes",
        "version",
        ("list", "graph_entry"),
        lambda: [
            builder.let("out", library.new_list("graph_entry")),
            library.each(
                library.accessor(builder.use("arg"), "tables"),
                "table",
                builder.let("table_id", library.accessor(builder.use("table"), "id")),
                builder.let("table_key", graph_id(library, GRAPH_ID_TABLE, builder.use("table_id"))),
                builder.let("table_renamed_from", library.accessor(builder.use("table"), "renamed_from")),
                sorted_put(
                    library,
                    builder.use("out"),
                    library.make_record(
                        "graph_entry",
                        entry("key", builder.use("table_key")),
                        entry("deps", library.new_list("str")),
                        entry(
                            "body",
                            library.variant("node", "table", library.call("node_table_new", builder.use("table"))),
                        ),
                    ),
                    lambda graph_entry: builder.field(graph_entry, "key"),
                ),
                library.each(
                    library.accessor(builder.use("table"), "fields"),
                    "field",
                    sorted_put(
                        library,
                        builder.use("out"),
                        library.make_record(
                            "graph_entry",
                            entry(
                                "key",
                                graph_id(
                                    library,
                                    GRAPH_ID_FIELD,
                                    builder.use("table_id"),
                                    library.accessor(builder.use("field"), "key"),
                                ),
                            ),
                            entry("deps", library.new_list("str", builder.use("table_key"))),
                            entry(
                                "body",
                                library.variant(
                                    "node",
                                    "field",
                                    library.make_record(
                                        "node_field",
                                        entry("def", builder.use("field")),
                                        entry("table_id", builder.use("table_id")),
                                        entry("table_renamed_from", builder.use("table_renamed_from")),
                                    ),
                                ),
                            ),
                        ),
                        lambda graph_entry: builder.field(graph_entry, "key"),
                    ),
                ),
                library.each(
                    library.accessor(builder.use("table"), "indices"),
                    "index",
                    builder.let("dependencies", library.new_list("str", builder.use("table_key"))),
                    builder.let("old_ids", library.new_list("str")),
                    library.each(
                        library.accessor(builder.use("index"), "fields"),
                        "field_key",
                        library.push(
                            builder.use("dependencies"),
                            graph_id(library, GRAPH_ID_FIELD, builder.use("table_id"), builder.use("field_key")),
                        ),
                        library.push(
                            builder.use("old_ids"),
                            old_field_id(library, builder.use("table"), builder.use("field_key")),
                        ),
                    ),
                    sorted_put(
                        library,
                        builder.use("out"),
                        library.make_record(
                            "graph_entry",
                            entry(
                                "key",
                                graph_id(
                                    library,
                                    GRAPH_ID_INDEX,
                                    builder.use("table_id"),
                                    library.accessor(builder.use("index"), "id"),
                                ),
                            ),
                            entry("deps", builder.use("dependencies")),
                            entry(
                                "body",
                                library.variant(
                                    "node",
                                    "index",
                                    library.make_record(
                                        "node_index",
                                        entry("def", builder.use("index")),
                                        entry("table_id", builder.use("table_id")),
                                        entry("table_renamed_from", builder.use("table_renamed_from")),
                                        entry("fields_old_ids", builder.use("old_ids")),
                                    ),
                                ),
                            ),
                        ),
                        lambda graph_entry: builder.field(graph_entry, "key"),
                    ),
                ),
                library.each(
                    library.accessor(builder.use("table"), "constraints"),
                    "constraint",
                    builder.let("dependencies", library.new_list("str", builder.use("table_key"))),
                    *([] if foreign_key_remote_keys is None else [builder.let("remote_keys", library.new_list("str"))]),
                    builder.let(
                        "old_type",
                        library.match(
                            library.accessor(builder.use("constraint"), "type"),
                            "constraint_type",
                            [
                                (
                                    "primary_key",
                                    library.block_value(
                                        builder.let("old_ids", library.new_list("str")),
                                        library.each(
                                            builder.field(builder.use("constraint_type"), "fields"),
                                            "field_key",
                                            library.push(
                                                builder.use("dependencies"),
                                                graph_id(
                                                    library,
                                                    GRAPH_ID_FIELD,
                                                    builder.use("table_id"),
                                                    builder.use("field_key"),
                                                ),
                                            ),
                                            library.push(
                                                builder.use("old_ids"),
                                                old_field_id(library, builder.use("table"), builder.use("field_key")),
                                            ),
                                        ),
                                        library.variant(
                                            "constraint_type",
                                            "primary_key",
                                            library.make_record("primary_key", entry("fields", builder.use("old_ids"))),
                                        ),
                                    ),
                                ),
                                (
                                    "foreign_key",
                                    library.block_value(
                                        builder.let(
                                            "remote_table_id",
                                            builder.field(builder.use("constraint_type"), "remote_table"),
                                        ),
                                        library.push(
                                            builder.use("dependencies"),
                                            graph_id(library, GRAPH_ID_TABLE, builder.use("remote_table_id")),
                                        ),
                                        builder.let(
                                            "remote",
                                            library.unwrap(
                                                find(
                                                    library,
                                                    library.accessor(builder.use("arg"), "tables"),
                                                    lambda table: library.accessor(table, "id"),
                                                    builder.use("remote_table_id"),
                                                    "table",
                                                ),
                                                "remote table missing",
                                            ),
                                        ),
                                        builder.let("old_pairs", library.new_list(("tup", "str", "str"))),
                                        library.each(
                                            builder.field(builder.use("constraint_type"), "fields"),
                                            "pair",
                                            library.push(
                                                builder.use("dependencies"),
                                                graph_id(
                                                    library,
                                                    GRAPH_ID_FIELD,
                                                    builder.use("table_id"),
                                                    library.tuple_element(builder.use("pair"), 0),
                                                ),
                                            ),
                                            library.push(
                                                builder.use("dependencies"),
                                                graph_id(
                                                    library,
                                                    GRAPH_ID_FIELD,
                                                    builder.use("remote_table_id"),
                                                    library.tuple_element(builder.use("pair"), 1),
                                                ),
                                            ),
                                            library.push(
                                                builder.use("old_pairs"),
                                                builder.tuple(
                                                    old_field_id(
                                                        library,
                                                        builder.use("table"),
                                                        library.tuple_element(builder.use("pair"), 0),
                                                    ),
                                                    old_field_id(
                                                        library,
                                                        builder.use("remote"),
                                                        library.tuple_element(builder.use("pair"), 1),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        *([] if foreign_key_remote_keys is None else foreign_key_remote_keys(library)),
                                        library.variant(
                                            "constraint_type",
                                            "foreign_key",
                                            library.make_record(
                                                "foreign_key",
                                                entry("fields", builder.use("old_pairs")),
                                                entry(
                                                    "remote_table",
                                                    library.option_or(
                                                        library.accessor(builder.use("remote"), "renamed_from"),
                                                        "remote_renamed_from",
                                                        builder.use("remote_table_id"),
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
                        library,
                        builder.use("out"),
                        library.make_record(
                            "graph_entry",
                            entry(
                                "key",
                                graph_id(
                                    library,
                                    GRAPH_ID_CONSTRAINT,
                                    builder.use("table_id"),
                                    library.accessor(builder.use("constraint"), "id"),
                                ),
                            ),
                            entry("deps", builder.use("dependencies")),
                            entry(
                                "body",
                                library.variant(
                                    "node",
                                    "constraint",
                                    library.make_record(
                                        "node_constraint",
                                        entry("def", builder.use("constraint")),
                                        entry("table_id", builder.use("table_id")),
                                        entry("table_renamed_from", builder.use("table_renamed_from")),
                                        entry("type_old_ids", builder.use("old_type")),
                                        *(
                                            []
                                            if foreign_key_remote_keys is None
                                            else [entry("remote_keys", builder.use("remote_keys"))]
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        lambda graph_entry: builder.field(graph_entry, "key"),
                    ),
                ),
            ),
            library.return_value(builder.use("out")),
        ],
    )
