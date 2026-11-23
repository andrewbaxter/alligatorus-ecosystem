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
PRIM_DEBUG = {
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
INTS = ["any_int", "auto", "i16", "i32", "i64", "u32"]
FLOATS = ["any_float", "f32", "f64"]
TIMES = ["any_time", "utctime_s", "utctime_ms", "fixed_offset_time"]
# The constructible types (`type_<x>`, `field_<x>`).
USER_PRIMITIVES = ["auto", "bool", "bytes", "f32", "f64", "i16", "i32", "i64", "str", "u32", "utctime_ms", "utctime_s"]
USER_PRIM_TAG = {"str": "string"}


def declare_prim_rules(library):
    builder = library.builder
    for tag in PRIMITIVES:
        library.func("prim_" + tag, "()", "type_prim", lambda tag=tag: [library.ret(library.variant("type_prim", tag))])

    def some_prim(x):
        return library.ret(library.some("type_prim", x))

    def unify_types():
        left, r = builder.use("l"), builder.use("r")
        return [
            builder.let("l", library.a(0)),
            builder.let("r", library.a(1)),
            library.if_(library.call("prim_eq", builder.tuple(left, r)), some_prim(left)),
            library.if_(
                library.or_(
                    library.and_(library.is_tag(left, ["auto"]), library.is_tag(r, ["i64"])),
                    library.and_(library.is_tag(left, ["i64"]), library.is_tag(r, ["auto"])),
                ),
                some_prim(left),
            ),
            library.if_(library.is_tag(left, ["any_null"]), some_prim(r)),
            library.if_(library.is_tag(r, ["any_null"]), some_prim(left)),
            library.if_(library.and_(library.is_tag(left, ["any_time"]), library.is_tag(r, TIMES)), some_prim(r)),
            library.if_(library.and_(library.is_tag(r, ["any_time"]), library.is_tag(left, TIMES)), some_prim(left)),
            library.if_(library.and_(library.is_tag(left, ["any_float"]), library.is_tag(r, FLOATS)), some_prim(r)),
            library.if_(library.and_(library.is_tag(r, ["any_float"]), library.is_tag(left, FLOATS)), some_prim(left)),
            library.if_(library.and_(library.is_tag(left, ["any_int"]), library.is_tag(r, FLOATS)), some_prim(r)),
            library.if_(library.and_(library.is_tag(r, ["any_int"]), library.is_tag(left, FLOATS)), some_prim(left)),
            library.if_(
                library.and_(library.is_tag(left, ["any_int"]), library.is_tag(r, INTS)),
                library.if_(library.is_tag(r, ["i16"]), some_prim(library.variant("type_prim", "i32"))),
                some_prim(r),
            ),
            library.if_(
                library.and_(library.is_tag(r, ["any_int"]), library.is_tag(left, INTS)),
                library.if_(library.is_tag(left, ["i16"]), some_prim(library.variant("type_prim", "i32"))),
                some_prim(left),
            ),
            library.ret(library.none("type_prim")),
        ]

    # the crate's `unify_types`: the type both sides can be, if any
    library.func("unify_types", ("tup", "type_prim", "type_prim"), ("opt", "type_prim"), unify_types)


def fk_remote_keys(library):
    """Postgres requires a unique constraint or index on the referenced fields: their keys, in `rkeys`."""
    builder = library.builder
    return [
        builder.let("remote_fields", library.new_list("str")),
        library.each(
            builder.field(builder.use("ct"), "fields"),
            "pr",
            library.push(builder.use("remote_fields"), library.tuple_element(builder.use("pr"), 1)),
        ),
        library.each(
            library.g(builder.use("remote"), "constraints"),
            "rc",
            builder.match_of(
                library.g(builder.use("rc"), "type"),
                "rpk",
                builder.sequence(),
                (
                    "primary_key",
                    library.if_(
                        library.call(
                            "str_set_eq",
                            builder.tuple(builder.field(builder.use("rpk"), "fields"), builder.use("remote_fields")),
                        ),
                        library.push(
                            builder.use("rkeys"),
                            graph_id(
                                library, GRAPH_ID_CONSTRAINT, builder.use("rt_key"), library.g(builder.use("rc"), "id")
                            ),
                        ),
                    ),
                ),
            ),
        ),
        library.each(
            library.g(builder.use("remote"), "indices"),
            "ri",
            library.if_(
                library.and_(
                    library.g(builder.use("ri"), "unique"),
                    library.call(
                        "str_set_eq",
                        builder.tuple(library.g(builder.use("ri"), "fields"), builder.use("remote_fields")),
                    ),
                ),
                library.push(
                    builder.use("rkeys"),
                    graph_id(library, GRAPH_ID_INDEX, builder.use("rt_key"), library.g(builder.use("ri"), "id")),
                ),
            ),
        ),
        library.each(builder.use("rkeys"), "rk", library.push(builder.use("deps"), builder.use("rk"))),
    ]


def declare(library):
    builder = library.builder
    schema_common.declare_types(
        library, PRIMITIVES, PRIM_DEBUG, SQL_TYPE, USER_PRIMITIVES, USER_PRIM_TAG, declare_prim_rules
    )
    schema_common.declare_versions(library)
    schema_common.declare_nodes(library, [("remote_keys", ("list", "str"))])
    # whether two lists hold the same strings (a `BTreeSet` comparison)
    library.func(
        "str_set_eq",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            library.each(
                library.a(0),
                "x",
                library.if_(
                    library.not_(contains(library, library.a(1), lambda y: y, builder.use("x"))),
                    library.ret(library.false()),
                ),
            ),
            library.each(
                library.a(1),
                "x",
                library.if_(
                    library.not_(contains(library, library.a(0), lambda y: y, builder.use("x"))),
                    library.ret(library.false()),
                ),
            ),
            library.ret(library.true()),
        ],
    )
    schema_common.declare_to_migrate_nodes(library, fk_remote_keys)
