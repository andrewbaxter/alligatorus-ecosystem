"""good-ormning-pg.atz, schema part: the SQL types, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `pg::types`, `pg::schema`, `pg::graph` and the `Version`
handles of `pg/mod.rs`)."""

from . import schema_common
from .common import contains
from .schema_common import GRAPH_ID_CONSTRAINT, GRAPH_ID_INDEX, graph_id

# SimpleSimpleType; the crate's chrono/jiff variants are the time types without the Rust library (all stored as
# `timestamp with time zone`).
PRIMITIVES = [
    "any_float",
    "any_int",
    "any_time",
    "any_null",
    "auto",
    "bool",
    "bytes",
    "f32",
    "f64",
    "fixed_offset_time",
    "i16",
    "i32",
    "i64",
    "string",
    "u32",
    "utctime_ms",
    "utctime_s",
]
# The crate's Debug names (without the time library suffix), for messages.
PRIMITIVE_DEBUG = {
    "any_float": "AnyFloat",
    "any_int": "AnyInt",
    "any_time": "AnyTime",
    "any_null": "AnyNull",
    "auto": "Auto",
    "bool": "Bool",
    "bytes": "Bytes",
    "f32": "F32",
    "f64": "F64",
    "fixed_offset_time": "FixedOffsetTime",
    "i16": "I16",
    "i32": "I32",
    "i64": "I64",
    "string": "String",
    "u32": "U32",
    "utctime_ms": "UtcTimeMs",
    "utctime_s": "UtcTimeS",
}
SQL_TYPE = {
    "auto": "bigserial",
    "i16": "smallint",
    "any_null": "int",
    "any_int": "int",
    "i32": "int",
    "i64": "bigint",
    "any_time": "timestamp with time zone",
    "u32": "bigint",
    "f32": "real",
    "any_float": "double precision",
    "f64": "double precision",
    "bool": "bool",
    "string": "text",
    "bytes": "bytea",
    "utctime_s": "timestamp with time zone",
    "utctime_ms": "timestamp with time zone",
    "fixed_offset_time": "timestamp with time zone",
}
INTEGERS = ["any_int", "auto", "i16", "i32", "i64", "u32"]
FLOATS = ["any_float", "f32", "f64"]
TIMES = ["any_time", "utctime_s", "utctime_ms", "fixed_offset_time"]
# The constructible types (`type_<x>`, `field_<x>`).
USER_PRIMITIVES = ["auto", "bool", "bytes", "f32", "f64", "i16", "i32", "i64", "str", "u32", "utctime_ms", "utctime_s"]
USER_PRIMITIVE_TAG = {"str": "string"}


def declare_primitive_rules(library):
    builder = library.builder
    for tag in PRIMITIVES:
        library.function(
            "primitive_" + tag,
            "()",
            "type_prim",
            lambda tag=tag: [library.return_value(library.variant("type_prim", tag))],
        )

    def some_primitive(primitive):
        return library.return_value(library.some("type_prim", primitive))

    def unify_types():
        left, right = builder.use("left"), builder.use("right")
        return [
            builder.let("left", library.argument_element(0)),
            builder.let("right", library.argument_element(1)),
            library.if_(library.call("primitive_equal", builder.tuple(left, right)), some_primitive(left)),
            library.if_(
                library.or_(
                    library.and_(library.is_tag(left, ["auto"]), library.is_tag(right, ["i64"])),
                    library.and_(library.is_tag(left, ["i64"]), library.is_tag(right, ["auto"])),
                ),
                some_primitive(left),
            ),
            library.if_(library.is_tag(left, ["any_null"]), some_primitive(right)),
            library.if_(library.is_tag(right, ["any_null"]), some_primitive(left)),
            library.if_(
                library.and_(library.is_tag(left, ["any_time"]), library.is_tag(right, TIMES)), some_primitive(right)
            ),
            library.if_(
                library.and_(library.is_tag(right, ["any_time"]), library.is_tag(left, TIMES)), some_primitive(left)
            ),
            library.if_(
                library.and_(library.is_tag(left, ["any_float"]), library.is_tag(right, FLOATS)), some_primitive(right)
            ),
            library.if_(
                library.and_(library.is_tag(right, ["any_float"]), library.is_tag(left, FLOATS)), some_primitive(left)
            ),
            library.if_(
                library.and_(library.is_tag(left, ["any_int"]), library.is_tag(right, FLOATS)), some_primitive(right)
            ),
            library.if_(
                library.and_(library.is_tag(right, ["any_int"]), library.is_tag(left, FLOATS)), some_primitive(left)
            ),
            library.if_(
                library.and_(library.is_tag(left, ["any_int"]), library.is_tag(right, INTEGERS)),
                library.if_(library.is_tag(right, ["i16"]), some_primitive(library.variant("type_prim", "i32"))),
                some_primitive(right),
            ),
            library.if_(
                library.and_(library.is_tag(right, ["any_int"]), library.is_tag(left, INTEGERS)),
                library.if_(library.is_tag(left, ["i16"]), some_primitive(library.variant("type_prim", "i32"))),
                some_primitive(left),
            ),
            library.return_value(library.none("type_prim")),
        ]

    # the crate's `unify_types`: the type both sides can be, if any
    library.function("unify_types", ("tup", "type_prim", "type_prim"), ("opt", "type_prim"), unify_types)


def foreign_key_remote_keys(library):
    """Postgres requires a unique constraint or index on the referenced fields: their keys, in `remote_keys`."""
    builder = library.builder
    return [
        builder.let("remote_fields", library.new_list("str")),
        library.each(
            builder.field(builder.use("constraint_type"), "fields"),
            "field_pair",
            library.push(builder.use("remote_fields"), library.tuple_element(builder.use("field_pair"), 1)),
        ),
        library.each(
            library.accessor(builder.use("remote"), "constraints"),
            "remote_constraint",
            builder.match_of(
                library.accessor(builder.use("remote_constraint"), "type"),
                "remote_primary_key",
                builder.sequence(),
                (
                    "primary_key",
                    library.if_(
                        library.call(
                            "string_set_equal",
                            builder.tuple(
                                builder.field(builder.use("remote_primary_key"), "fields"), builder.use("remote_fields")
                            ),
                        ),
                        library.push(
                            builder.use("remote_keys"),
                            graph_id(
                                library,
                                GRAPH_ID_CONSTRAINT,
                                builder.use("remote_table_id"),
                                library.accessor(builder.use("remote_constraint"), "id"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        library.each(
            library.accessor(builder.use("remote"), "indices"),
            "remote_index",
            library.if_(
                library.and_(
                    library.accessor(builder.use("remote_index"), "unique"),
                    library.call(
                        "string_set_equal",
                        builder.tuple(
                            library.accessor(builder.use("remote_index"), "fields"), builder.use("remote_fields")
                        ),
                    ),
                ),
                library.push(
                    builder.use("remote_keys"),
                    graph_id(
                        library,
                        GRAPH_ID_INDEX,
                        builder.use("remote_table_id"),
                        library.accessor(builder.use("remote_index"), "id"),
                    ),
                ),
            ),
        ),
        library.each(
            builder.use("remote_keys"),
            "remote_key",
            library.push(builder.use("dependencies"), builder.use("remote_key")),
        ),
    ]


def declare(library):
    builder = library.builder
    schema_common.declare_types(
        library, PRIMITIVES, PRIMITIVE_DEBUG, SQL_TYPE, USER_PRIMITIVES, USER_PRIMITIVE_TAG, declare_primitive_rules
    )
    schema_common.declare_versions(library)
    schema_common.declare_nodes(library, [("remote_keys", ("list", "str"))])
    # whether two lists hold the same strings (a `BTreeSet` comparison)
    library.function(
        "string_set_equal",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            library.each(
                library.argument_element(0),
                "element",
                library.if_(
                    library.not_(
                        contains(library, library.argument_element(1), lambda value: value, builder.use("element"))
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.each(
                library.argument_element(1),
                "element",
                library.if_(
                    library.not_(
                        contains(library, library.argument_element(0), lambda value: value, builder.use("element"))
                    ),
                    library.return_value(library.false()),
                ),
            ),
            library.return_value(library.true()),
        ],
    )
    schema_common.declare_to_migrate_nodes(library, foreign_key_remote_keys)
