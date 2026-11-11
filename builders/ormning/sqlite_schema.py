"""good-ormning-sqlite.atz, schema part: the SQL types, the version builder (tables, fields, indices, constraints,
custom types) and the migration graph nodes (the crate's `sqlite::types`, `sqlite::schema`, `sqlite::graph` and the
`Version` handles of `sqlite/mod.rs`)."""

from ..eco_mb import p
from . import schema_common
from .common import sorted_put
from .schema_common import check_open, mk_type, new_field

# SimpleSimpleType; the crate's chrono/jiff variants are the time types without the Rust library: `utctime_s` is
# stored as integer seconds, `utctime_ms` as text with milliseconds, `fixed_offset_time` as RFC 3339 text.
PRIMS = [
    "any_float",
    "any_int",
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
# The crate's Debug names, for messages.
PRIM_DEBUG = {
    "any_float": "AnyFloat",
    "any_int": "AnyInt",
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
    "auto": "integer",
    "i16": "integer",
    "any_null": "integer",
    "any_int": "integer",
    "i32": "integer",
    "i64": "integer",
    "u32": "integer",
    "f32": "real",
    "any_float": "real",
    "f64": "real",
    "bool": "integer",
    "string": "text",
    "bytes": "blob",
    "utctime_s": "integer",
    "utctime_ms": "text",
    "fixed_offset_time": "text",
}
# The constructible types (`type_<x>`, `field_<x>`).
USER_PRIMS = ["auto", "bool", "bytes", "f32", "f64", "i16", "i32", "i64", "str", "u32", "utctime_ms", "utctime_s"]
USER_PRIM_TAG = {"str": "string"}


def declare(L):
    e = L.e
    schema_common.declare_types(L, PRIMS, PRIM_DEBUG, SQL_TYPE, USER_PRIMS, USER_PRIM_TAG, None)
    schema_common.declare_versions(L)
    L.func(
        "table_rowid_field",
        ("tup", "table", ("opt", "str")),
        "field",
        lambda: [
            check_open(L, L.g(L.a(0), "version")),
            e.let(
                "f",
                new_field(
                    L,
                    L.a(0),
                    L.s("rowid"),
                    L.opt_or(L.a(1), "id", L.s("rowid")),
                    L.mk("field_type", p("migration_default", L.none("expr")), p("type", mk_type(L, "auto"))),
                ),
            ),
            sorted_put(L, L.g(L.a(0), "fields"), e.v("f"), lambda f: L.g(f, "key")),
            L.ret(e.v("f")),
        ],
    )
    schema_common.declare_nodes(L, [])
    schema_common.declare_to_migrate_nodes(L, None)
