"""good-ormning-pg.atz, schema part: the SQL types, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `pg::types`, `pg::schema`, `pg::graph` and the `Version`
handles of `pg/mod.rs`)."""

from . import schema_common
from .common import contains
from .schema_common import GID_CONSTRAINT, GID_INDEX, gid

# SimpleSimpleType; the crate's chrono/jiff variants are the time types without the Rust library (all stored as
# `timestamp with time zone`).
PRIMS = [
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
USER_PRIMS = ["auto", "bool", "bytes", "f32", "f64", "i16", "i32", "i64", "str", "u32", "utctime_ms", "utctime_s"]
USER_PRIM_TAG = {"str": "string"}


def declare_prim_rules(L):
    e = L.e
    for tag in PRIMS:
        L.func("prim_" + tag, "()", "type_prim", lambda tag=tag: [L.ret(L.var("type_prim", tag))])

    def some_prim(x):
        return L.ret(L.some("type_prim", x))

    def unify_types():
        left, r = e.v("l"), e.v("r")
        return [
            e.let("l", L.a(0)),
            e.let("r", L.a(1)),
            L.if_(L.call("prim_eq", e.tup(left, r)), some_prim(left)),
            L.if_(
                L.or_(
                    L.and_(L.is_tag(left, ["auto"]), L.is_tag(r, ["i64"])),
                    L.and_(L.is_tag(left, ["i64"]), L.is_tag(r, ["auto"])),
                ),
                some_prim(left),
            ),
            L.if_(L.is_tag(left, ["any_null"]), some_prim(r)),
            L.if_(L.is_tag(r, ["any_null"]), some_prim(left)),
            L.if_(L.and_(L.is_tag(left, ["any_time"]), L.is_tag(r, TIMES)), some_prim(r)),
            L.if_(L.and_(L.is_tag(r, ["any_time"]), L.is_tag(left, TIMES)), some_prim(left)),
            L.if_(L.and_(L.is_tag(left, ["any_float"]), L.is_tag(r, FLOATS)), some_prim(r)),
            L.if_(L.and_(L.is_tag(r, ["any_float"]), L.is_tag(left, FLOATS)), some_prim(left)),
            L.if_(L.and_(L.is_tag(left, ["any_int"]), L.is_tag(r, FLOATS)), some_prim(r)),
            L.if_(L.and_(L.is_tag(r, ["any_int"]), L.is_tag(left, FLOATS)), some_prim(left)),
            L.if_(
                L.and_(L.is_tag(left, ["any_int"]), L.is_tag(r, INTS)),
                L.if_(L.is_tag(r, ["i16"]), some_prim(L.var("type_prim", "i32"))),
                some_prim(r),
            ),
            L.if_(
                L.and_(L.is_tag(r, ["any_int"]), L.is_tag(left, INTS)),
                L.if_(L.is_tag(left, ["i16"]), some_prim(L.var("type_prim", "i32"))),
                some_prim(left),
            ),
            L.ret(L.none("type_prim")),
        ]

    # the crate's `unify_types`: the type both sides can be, if any
    L.func("unify_types", ("tup", "type_prim", "type_prim"), ("opt", "type_prim"), unify_types)


def fk_remote_keys(L):
    """Postgres requires a unique constraint or index on the referenced fields: their keys, in `rkeys`."""
    e = L.e
    return [
        e.let("remote_fields", L.new_list("str")),
        L.each(
            e.fld(e.v("ct"), "fields"),
            "pr",
            L.push(e.v("remote_fields"), L.at(e.v("pr"), 1)),
        ),
        L.each(
            L.g(e.v("remote"), "constraints"),
            "rc",
            e.match_of(
                L.g(e.v("rc"), "type"),
                "rpk",
                e.seq(),
                (
                    "primary_key",
                    L.if_(
                        L.call(
                            "str_set_eq",
                            e.tup(e.fld(e.v("rpk"), "fields"), e.v("remote_fields")),
                        ),
                        L.push(
                            e.v("rkeys"),
                            gid(L, GID_CONSTRAINT, e.v("rt_key"), L.g(e.v("rc"), "id")),
                        ),
                    ),
                ),
            ),
        ),
        L.each(
            L.g(e.v("remote"), "indices"),
            "ri",
            L.if_(
                L.and_(
                    L.g(e.v("ri"), "unique"),
                    L.call(
                        "str_set_eq",
                        e.tup(L.g(e.v("ri"), "fields"), e.v("remote_fields")),
                    ),
                ),
                L.push(e.v("rkeys"), gid(L, GID_INDEX, e.v("rt_key"), L.g(e.v("ri"), "id"))),
            ),
        ),
        L.each(e.v("rkeys"), "rk", L.push(e.v("deps"), e.v("rk"))),
    ]


def declare(L):
    e = L.e
    schema_common.declare_types(L, PRIMS, PRIM_DEBUG, SQL_TYPE, USER_PRIMS, USER_PRIM_TAG, declare_prim_rules)
    schema_common.declare_versions(L)
    schema_common.declare_nodes(L, [("remote_keys", ("list", "str"))])
    # whether two lists hold the same strings (a `BTreeSet` comparison)
    L.func(
        "str_set_eq",
        ("tup", ("list", "str"), ("list", "str")),
        "bool",
        lambda: [
            L.each(L.a(0), "x", L.if_(L.not_(contains(L, L.a(1), lambda y: y, e.v("x"))), L.ret(L.false()))),
            L.each(L.a(1), "x", L.if_(L.not_(contains(L, L.a(0), lambda y: y, e.v("x"))), L.ret(L.false()))),
            L.ret(L.true()),
        ],
    )
    schema_common.declare_to_migrate_nodes(L, fk_remote_keys)
