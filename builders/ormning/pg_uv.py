"""good_ormning_pg_uv.atz: the dynamic part of good-ormning's postgres code (the crate's generated `migrate`,
`get_schema_version` and query functions: good-ormning-0.8.1 src/pg/mod.rs, good-ormning-core's
src/pg/query/generate.rs), as llvm coroutines over the async client postgres_uv.atz. An application builds its
schema versions, migration and queries with good_ormning_pg.atz one stage up (a lowered block yielding a record of the
`build_query` and `migrate` results: constants at the application's top level) and hands them to this module's
functions, which make the coroutines, awaited from the application's coroutines (`.call(...)`) on the executor
(executor_uv.atz).

Constant functions:
- `dynamic(postgres)`, `postgres` the application's postgres_uv.atz client record (`client(setup(()))`): the record
  `dynamic` the other functions take: the error union below (made once, so every coroutine made over the same
  `dynamic` throws the same type: `dynamic.error`), the codecs (an encoder and a decoder per type below) and the client
  parts they use.
- `queries({dynamic, queries: {<name>: {query, order}, ...}})` -> `{<name>: coroutine, ...}`: `query` a built query
  (good_ormning_pg.atz's `build_query` result, `query_res`), `order` a constant tuple of parameter names (the crate's
  `arg_order` of `generate_query_functions`, which its query macros pass: the macro's parameter order). Per query the
  coroutine `good_ormning_pg_uv_<name>(connection, parameter_0, ...)`: `connection` the connection
  (`postgres.connection_mut`), then the query's parameters (`parameter_<i>` is the
  statement's `$<i+1>`, the parameters in first-appearance order) by the types below, sorted by the position of their
  names in `order`, the unlisted ones first. It sends the statement through `postgres.query_parameters` (the extended
  protocol: every parameter with its type oid, binary; every result column binary) and returns by the res count: none:
  nothing; maybe_one: an option of the first row (more rows are ignored, as the crate's `res.first()`); one: the row
  (any other row count is `rows`); many: a vec of the rows. A row with one output and no `res_name` is that output's
  value, else a record by output name. A query whose build failed is the function's compile error (the build's
  messages). Two `queries` calls in one application must not share a query name (the coroutines' names are
  `good_ormning_pg_uv_<name>`).
- `callback_type`: the option type over a coroutine record (`coroutine_function`/`coroutine_dependency` results, what
  executor_uv.atz's `task` takes): `migration`'s `callback`, `callback_type.some(coroutine)` or
  `callback_type.none(())`.

Host functions (the application's top level, where its own coroutines are host values):
- `versions(migration_res)` -> type: the enumeration (enum_llvm.atz) of the migration's versions (good_ormning_pg.atz's
  `migrate` result), a variant without payload per version number, named `version_<N>` (`version_0`, `version_1`, ...),
  in the migration's order: what a migration callback matches on. One enumeration per call: the application makes it
  once, before its callback coroutine (whose type names it), and gives it to `migration`. A migration whose build failed
  is the function's compile error (the build's messages).
- `migration({dynamic, migration: migration_res, version, callback: callback_type})` -> `{migrate,
  get_schema_version}`: two coroutines over `connection` (`postgres.connection_mut`); `version` the migration's
  enumeration (`versions(migration)`):
  - `migrate(connection)`: the crate's algorithm: the init statements (creating `__good_version`), then a loop: `begin`;
    the lock statement (`update __good_version set lock = 1 where rid = 0 and lock = 0 returning version`); no row
    (another migration holds the lock): `rollback`, wait 100 ms (`executor.sleep` on the connection's stream's loop),
    again; a version past the latest is `version
    {latest, found}`; then each version newer than the database's: its statements, the version set (`$1` = its number,
    int8), then the callback, when one was given, awaited in place on `(version.version_<N>, connection)`: that
    version's variant and the same connection, inside the transaction; then the unlock statement and `commit`. A failure
    after `begin` (the lock statement's, the callback's included) sends `rollback`, then is rethrown (what tokio's
    `Transaction` drop does); a failing `rollback` is itself the error thrown.
  - `get_schema_version(connection)` -> option(i64): the init statements, then the version: none for no row or -1.
  The callback is the application's own coroutine `(version_variant: version, connection: postgres.connection_mut) ->
  void throws dynamic.error` (`coroutine_function` over `function_throws`; another declared type is `migration`'s
  compile error naming it), as a rule a `match` on `version_variant` awaiting that version's queries (`queries`
  coroutines built against it) on `connection`: the crate's migrate callback over its
  `Db<Name>Versions` enum. The connection is a parameter beside the version, not the variant's payload: a mutable borrow
  cannot be a union payload (a reference kept in an aggregate carries a lifetime level, lifetimes.atz, and a level
  reference is shared), and the crate's variants wrap the transaction they own by value (`V<n>(Db<n>(txn))`) while this
  `migrate` borrows the connection. A migration whose build failed is the function's compile error (the build's
  messages).

Types (parameters / results; the oid sent with a parameter and the oids a result column is accepted with):
| good-ormning prim | llvm parameter | llvm result | param oid | result oids | array oids |
| auto, i64 | i64 | i64 | 20 int8 | 20 | 1016 |
| i16 | i16 | i16 | 21 int2 | 21 | 1005 |
| i32, any_int, any_null | i32 | i32 | 23 int4 | 23 | 1007 |
| u32 | u32 | u32 | 20 int8 | 20, 0..4294967295 else `range` | 1016 |
| f32 | f32 | f32 | 700 float4 | 700 | 1021 |
| f64, any_float | f64 | f64 | 701 float8 | 701 | 1022 |
| bool | i1 | i1 | 16 bool | 16 | 1000 |
| string | `buffer_ref` | owned `buffer` (the bytes) | 25 text | 25, 1043, 1042, 19, 705 | 1009 (+ 1015, 1014, 1003) |
| bytes | `buffer_ref` | owned `buffer` | 17 bytea | 17 | 1001 |
| utctime_s, utctime_ms, any_time | `timestamp` | `timestamp` | 1184 timestamptz | 1184 (in jiff's range) | 1185 |
| fixed_offset_time | `fixed` (sends the instant) | `fixed`, offset `{seconds: 0}` | 1184 | 1184 (as a time) | 1185 |
(`buffer`, `buffer_ref`: the client's, `postgres.buffer`.) A custom type is its base prim. `opt` is option(T) (a NULL is
none; the parameter of an owned base, text or bytes, is the option's `ref`), `arr` a vec(T) (borrowed: the vec's `ref`),
`arr` of `opt` a vec(option(T)) (NULL elements); arrays are one-dimensional (an empty one has no dimensions). Values are
postgres' binary formats (big endian; timestamptz = microseconds since 2000-01-01 UTC). Times are jiff_llvm.atz's (the
jiff port, kit_native.py; the x86_64 build, as this module is Linux's): `timestamp` is jiff's (`{second: i64,
nanosecond: i32}`, the crate's jiff mode `jiff::Timestamp`), `fixed` the record `{timestamp: jiff timestamp, offset:
jiff offset}`; a timestamp is sent as `timestamp_as_microsecond` minus 946684800000000 (2000-01-01 in microseconds since
the epoch) and received through `timestamp_from_microsecond` of the column's microseconds plus that offset, so postgres'
microsecond precision is kept both ways; a column outside jiff's timestamp range (-9999-01-01..9999-12-31) is `range`.
`fixed` (`dynamic.codecs.fixed.result`) stands for the crate's chrono `DateTime<FixedOffset>`, an instant with its
offset (jiff has no fixed-offset type: the record is this port's); a timestamptz carries no offset, so a result's is 0.
good_ormning_pg.atz's `types` has no fixed_offset_time, so no parameter or field has it; only a literal does, which
postgres types as text: its column is an `oid` error (as the crate's `DateTime<FixedOffset>` refuses a text column).

Errors: `dynamic.error`, a union thrown (an llvm exception) by every coroutine:
- `client {sql, error}`: the client's `error` (postgres.error: io, protocol, auth, server) for the statement `sql` (an
  owned copy of its text);
- `version {latest, found}`: the database is at a version past the migration's latest;
- `null {sql, column}`: a NULL in a non-opt column (or a NULL element of a non-opt array);
- `length {sql, column}`: a fixed-size value of another byte length;
- `oid {sql, column, oid}`: a column (or an array's element type) of an oid the type doesn't accept;
- `range {sql, column}`: a u32 result outside 0..4294967295, or a timestamptz outside jiff's timestamp range;
- `array {sql, column}`: a malformed array (not one dimension, a truncated header or element);
- `rows {sql, count}`: a `one` query returned `count` rows.

Ownership: owned parameters are borrowed for the call (`buffer_ref`, option and vec `ref`s); results are owned by the
caller; the coroutines hold nothing past a call.

Not ported: the crate's generated Rust types (custom types are their base values; there are no newtypes), the
`res_name` struct names (a record is structural), chrono (every time type is jiff's `timestamp`; `fixed` holds one
with an offset), and `tokio_postgres::GenericClient` (the connection is postgres_uv.atz's, a transaction is the
statements on it).
"""

from ..core import values
from ..source_builder import entry
from ..llvm.kit import Kit, equal_any
from ..llvm.kit import coroutine_record_constant_type, coroutine_record_type
from ..target_builder import (
    TargetLlvm,
    argument,
    and_bool,
    body,
    bound_type,
    code_value_type,
    const_argument,
    const_eval_in,
    convert,
    error_code_value,
    errors_type,
    fail_eresult,
    fail_module,
    graft,
    is_equal,
    loc,
    module_fail,
    module_must,
    ok_code_value,
    option_types_same,
    pointer_at,
    return_method,
    dynamic_xx,
    set_function,
    spec_type,
    type_description,
    unwrap_code_value_method,
    loc_type,
    lower_times,
    wrapper_data,
    xx,
    xx_type,
)
from ..uv import tasks
from . import pg

FILE = "good_ormning_pg_uv.atz"
LABEL = "good_ormning_pg_uv"
IMPORTS = [
    "lib",
    "vec",
    "option",
    "union",
    "enum",
    "jiff",
    "lifetimes",
    "executor",
    "byte_slice_of",
    "values",
    "good_ormning_pg",
]
_TARGET = TargetLlvm()

# the members of the postgres_uv client the dynamic record takes (`postgres_<name>` in its body)
POSTGRES_SPEC = [
    ("connection_mut", "type"),
    ("buffer", "type"),
    ("buffer_ref", "type"),
    ("buffer_mut", "type"),
    ("oids_ref", "type"),
    ("columns_ref", "type"),
    ("result", "type"),
    ("error", "type"),
    ("type_Column", "type"),
    ("buffer_new", "wrapper"),
    ("columns_new", "wrapper"),
    ("oids_new", "wrapper"),
    ("column_null", "wrapper"),
    ("column_value", "wrapper"),
    ("query_parameters", ("record", [("call", "wrapper")])),
]
# codec base -> (value type binding, owned (passed borrowed), parameter oid, array oid, result oids, array result oids)
BASES = {
    "i16": ("type_i16", False, 21, 1005, [21], [1005]),
    "i32": ("type_i32", False, 23, 1007, [23], [1007]),
    "i64": ("type_i64", False, 20, 1016, [20], [1016]),
    "u32": ("type_u32", False, 20, 1016, [20], [1016]),
    "f32": ("type_f32", False, 700, 1021, [700], [1021]),
    "f64": ("type_f64", False, 701, 1022, [701], [1022]),
    "bool": ("type_i1", False, 16, 1000, [16], [1000]),
    "text": ("postgres_buffer", True, 25, 1009, [25, 1043, 1042, 19, 705], [1009, 1015, 1014, 1003]),
    "bytes": ("postgres_buffer", True, 17, 1001, [17], [1001]),
    "time": ("type_time", False, 1184, 1185, [1184], [1185]),
    "fixed": ("type_fixed", False, 1184, 1185, [1184], [1185]),
}
# fixed-size bases: their byte count
SIZES = {"i16": 2, "i32": 4, "i64": 8, "u32": 8, "f32": 4, "f64": 8, "bool": 1, "time": 8, "fixed": 8}
SHAPES = ["", "opt_", "arr_", "arr_opt_"]
# a shape's key in `base_codecs`' result
SHAPE_KEYS = {"": "plain", "opt_": "opt", "arr_": "arr", "arr_opt_": "arr_opt"}
CODEC_NAMES = [shape + base for base in BASES for shape in SHAPES]
CODEC_SPEC = (
    "record",
    [("parameter", "type"), ("result", "type"), ("encode", "wrapper"), ("decode", "wrapper"), ("oid", "int")],
)
# `base_codecs`' argument: a base's names (`base_<name>`) and the dynamic record's members its codecs use
BASE_CODECS_SPEC = [
    ("base_name", "string"),
    ("base_oid", "int"),
    ("base_array_oid", "int"),
    *[(name, "value") for name in ["base_put", "base_get", "base_accepts", "base_accepts_array"]],
    *[
        (name, "type")
        for name in ["base_parameter_type", "base_value_type", "base_option_parameter", "base_option_type"]
    ],
    ("base_option_some", "wrapper"),
    ("base_option_none", "wrapper"),
    ("base_vec_ref", "type"),
    ("base_vec_type", "type"),
    ("base_vec_new", "wrapper"),
    ("base_vec_option_ref", "type"),
    ("base_vec_option_type", "type"),
    ("base_vec_option_new", "wrapper"),
    *[(name, "type") for name in ["postgres_buffer_ref", "postgres_type_Column", "result_ref", "error"]],
    # the dynamic record's own dependencies and the postgres record's wrappers are values, the error union's
    # constructors lowering wrappers
    *[
        (name, "value")
        for name in [
            "postgres_buffer_new",
            "postgres_column_value",
            "postgres_column_null",
            "big_endian_get",
            "big_endian_put",
            "text_copy",
        ]
    ],
    *[(name, "wrapper") for name in ["error_null", "error_array", "error_oid"]],
]
# the good-ormning prim -> the codec base
PRIMITIVE_BASES = {
    "any_float": "f64",
    "any_int": "i32",
    "any_time": "time",
    "any_null": "i32",
    "auto": "i64",
    "bool": "bool",
    "bytes": "bytes",
    "f32": "f32",
    "f64": "f64",
    "fixed_offset_time": "fixed",
    "i16": "i16",
    "i32": "i32",
    "i64": "i64",
    "string": "text",
    "u32": "u32",
    "utctime_ms": "time",
    "utctime_s": "time",
}
ERROR_KINDS = {
    "client": [("sql", "postgres_buffer"), ("error", "postgres_error")],
    "version": [("latest", "type_i64"), ("found", "type_i64")],
    "null": [("sql", "postgres_buffer"), ("column", "type_usize")],
    "length": [("sql", "postgres_buffer"), ("column", "type_usize")],
    "oid": [("sql", "postgres_buffer"), ("column", "type_usize"), ("oid", "type_i32")],
    "range": [("sql", "postgres_buffer"), ("column", "type_usize")],
    "array": [("sql", "postgres_buffer"), ("column", "type_usize")],
    "rows": [("sql", "postgres_buffer"), ("count", "type_usize")],
}
# the dynamic record's fixed statements
STATIC_SQL = [("sql_begin", "begin"), ("sql_commit", "commit"), ("sql_rollback", "rollback")]
DYNAMIC_SPEC = [
    *[("postgres_" + name, member_spec) for name, member_spec in POSTGRES_SPEC],
    ("result_ref", "type"),
    ("error", "type"),
    *[("error_" + kind, "wrapper") for kind in ERROR_KINDS],
    ("text_copy", "wrapper"),
    ("run", ("record", [("call", "wrapper")])),
    ("i64_some", "wrapper"),
    ("i64_none", "wrapper"),
    *[(name, "wrapper") for name, _ in STATIC_SQL],
    ("codecs", ("map", CODEC_SPEC)),
]
PRIMITIVES = ["i8", "u8", "i16", "i32", "i64", "u32", "u64", "f32", "f64", "i1", "usize", "void"]
# 2000-01-01 (postgres' timestamp epoch) in microseconds since 1970-01-01
POSTGRES_EPOCH_MICROSECONDS = 946684800000000
# the jiff functions and types the time codecs use: binding -> jiff_llvm.atz export
JIFF_PARTS = {
    "type_time": "timestamp",
    "type_offset": "offset",
    "jiff_as_microsecond": "timestamp_as_microsecond",
    "jiff_from_microsecond": "timestamp_from_microsecond",
}
# the migration lock's retry wait (the crate's)
RETRY_MILLISECONDS = 100


class _Generator:
    """Staged code in the const functions' bodies (`Kit` depth 1: the bodies' host locals are lowered in)."""

    def __init__(self, builder):
        self.builder = builder
        self.kit = Kit(builder, 1)

    def lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def call(self, name, *arguments):
        builder = self.builder
        return builder.call(self.lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def await_(self, coroutine, *arguments):
        """The coroutine `coroutine` (the host local of its `call`) awaited in place."""
        builder = self.builder
        return builder.call(
            self.lower_use(coroutine), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def execute(self, text):
        """A statement without parameters (the owned byte vec binding `text`) run on `connection`: its result."""
        builder = self.builder
        return builder.module_builder.labeled(
            "__execute",
            builder.sequence(
                # the (empty) type and parameter vecs, bound: the call borrows them
                builder.let("__execute_oids", self.call("postgres_oids_new", builder.tuple())),
                builder.let("__execute_columns", self.call("postgres_columns_new", builder.tuple())),
                builder.module_builder.return_to(
                    "__execute",
                    self.await_(
                        "run_call",
                        builder.use("connection"),
                        builder.use(text),
                        builder.use("__execute_oids"),
                        builder.use("__execute_columns"),
                    ),
                ),
            ),
        )

    def usize(self, value):
        return self.kit.number(value, "type_usize")

    def throw(self, kind, **fields):
        builder = self.builder
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "throw")),
            builder.call(
                self.lower_use("error_" + kind), builder.record(*[entry(key, value) for key, value in fields.items()])
            ),
        )

    def throw_at(self, kind, **fields):
        """A decoding failure of the column `column` of the query `sql` (both bindings)."""
        builder = self.builder
        return self.throw(kind, sql=self.call("text_copy", builder.use("sql")), column=builder.use("column"), **fields)

    def owned_text(self, c_string):
        """A new owned byte vec of the text dependency host local `c_string`."""
        builder = self.builder
        kit = self.kit
        return builder.module_builder.labeled(
            "__owned_text",
            builder.sequence(
                builder.let("__owned_text_bytes", self.call("postgres_buffer_new", builder.tuple())),
                builder.call(
                    builder.field(builder.use("__owned_text_bytes"), "extend"),
                    builder.module_builder.as_(
                        builder.tuple(kit.c_string(c_string), kit.c_string_length(c_string)),
                        self.lower_use("byte_slice_of"),
                    ),
                ),
                builder.module_builder.return_to(
                    "__owned_text", builder.call_method_no_argument(builder.use("__owned_text_bytes"), "move")
                ),
            ),
        )

    def run_text(self, c_string, binding):
        """Statements (a list): the text dependency host local `c_string` run on `connection`, its result bound as
        `binding`."""
        builder = self.builder
        return [
            builder.let(binding + "_text", self.owned_text(c_string)),
            builder.let(binding, self.execute(binding + "_text")),
        ]

    def big_endian_get(self, buffer, at, count):
        """The `count` bytes of the byte vec `buffer` from `at` as a big endian u64."""
        return self.call("big_endian_get", buffer, at, count)

    def big_endian_put(self, buffer, value, count):
        """Statement: the low `count` bytes of the u64 `value` pushed onto `buffer`, big endian."""
        return self.call("big_endian_put", buffer, value, self.usize(count))

    def equals_any(self, value, values_):
        kit = self.kit
        return equal_any(self.builder, value, [kit.number(accepted, "type_i32") for accepted in values_], kit.or_)

    def decode_i64(self, result, sql):
        """Column 0 of row 0 of the result binding `result` (the statement `sql`) as an i64."""
        builder = self.builder
        decoder = builder.lower(
            builder.field(builder.call_method(builder.use("codecs"), "get", builder.string("i64")), "decode")
        )
        return builder.call(decoder, builder.tuple(builder.use(result), self.usize(0), self.usize(0), builder.use(sql)))


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("lib"), "function_throws"),
        builder.record(
            entry("parameters", builder.tuple(*[builder.use(type_binding) for type_binding in parameters])),
            entry("return_type", builder.use(return_type)),
            entry("throws", builder.use("error")),
        ),
    )


def _dependency(builder, statements, name, parameters, return_type, body_, coroutine=False, symbol=None):
    """A dependency of the dynamic record (a function, labeled `function`; or a coroutine), bound as `name`:
    `parameters` (name, type binding) pairs; `symbol` the host string expression of its name (default
    `good_ormning_pg_uv_<name>`)."""
    statements.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use("lib"), "coroutine_dependency" if coroutine else "function_dependency"),
                builder.record(
                    entry("name", builder.string("good_ormning_pg_uv_" + name) if symbol is None else symbol),
                    entry(
                        "parameters",
                        builder.tuple(
                            *[builder.string(parameter_name) for parameter_name, _type_binding in parameters]
                        ),
                    ),
                    entry(
                        "type",
                        _function_type(
                            builder, [type_binding for _type_binding, type_binding in parameters], return_type
                        ),
                    ),
                    entry(
                        "body", builder.stage(body_ if coroutine else builder.module_builder.labeled("function", body_))
                    ),
                ),
            ),
        )
    )


def _scratch(generator, unsigned):
    """Statements binding `__scratch_memory`, a zeroed stack block a float's bits go through, and `__scratch_pointer`,
    its address as a pointer to the unsigned integer `unsigned`; and the pointer as one to a type named by its suffix
    (`f32`, `f64`).
    """
    builder = generator.builder
    statements = [
        builder.let(
            "__scratch_memory",
            builder.call(
                builder.lower(builder.field(builder.use("values"), "zero")), generator.lower_use("type_scratch")
            ),
        ),
        builder.let(
            "__scratch_pointer",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "address_of")),
                builder.record(
                    entry("value", builder.use("__scratch_memory")),
                    entry("to", generator.lower_use("type_pointer_" + unsigned)),
                ),
            ),
        ),
    ]
    return statements, lambda type_suffix: convert(
        builder,
        generator.lower_use("pointer_cast"),
        builder.use("__scratch_pointer"),
        generator.lower_use("type_pointer_" + type_suffix),
    )


def _put_body(generator, base):
    """The body of `put_<base>(output, value)`: the binary form of `value` pushed onto the byte vec `output`."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    if base in ("text", "bytes"):
        return builder.call(
            builder.field(use("output"), "extend"), builder.call(builder.field(use("value"), "slice"), builder.tuple())
        )
    if base == "bool":
        return builder.call(
            builder.field(use("output"), "push"),
            builder.if_else(use("value"), kit.number(1, "type_u8"), kit.number(0, "type_u8")),
        )
    if base == "time":
        microseconds = kit.subtract(
            generator.call("jiff_as_microsecond", use("value")), kit.number(POSTGRES_EPOCH_MICROSECONDS, "type_i64")
        )
        return generator.big_endian_put(use("output"), kit.wrap(microseconds, "type_u64"), 8)
    if base == "fixed":
        return generator.call("put_time", use("output"), builder.field(use("value"), "timestamp"))
    if base in ("f32", "f64"):
        unsigned = "u32" if base == "f32" else "u64"
        scratch_statements, pointer_as = _scratch(generator, unsigned)
        return builder.sequence(
            *scratch_statements,
            builder.module_builder.set(pointer_at(builder, pointer_as(base), builder.number(0)), use("value")),
            builder.let("__bits", pointer_at(builder, use("__scratch_pointer"), builder.number(0))),
            generator.big_endian_put(
                use("output"),
                kit.wrap(
                    builder.module_builder.as_(use("__bits"), generator.lower_use("type_" + unsigned)), "type_u64"
                ),
                SIZES[base],
            ),
        )
    return generator.big_endian_put(use("output"), kit.wrap(use("value"), "type_u64"), SIZES[base])


def _get_body(generator, base):
    """The body of `get_<base>(bytes, at, count, sql, column)`: the value of the `count` bytes of `bytes` from `at`
    (column `column`)."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    statements = []
    if base in SIZES:
        statements.append(
            kit.if_(kit.not_equal(use("count"), generator.usize(SIZES[base])), generator.throw_at("length"))
        )
    raw = generator.big_endian_get(use("bytes"), use("at"), use("count"))

    def i64(value):
        return kit.number(value, "type_i64")

    if base in ("text", "bytes"):
        sub_slice = builder.call(
            builder.field(builder.call(builder.field(use("bytes"), "slice"), builder.tuple()), "sub"),
            builder.tuple(use("at"), kit.add(use("at"), use("count"))),
        )
        statements += [
            builder.let("output", generator.call("postgres_buffer_new", builder.tuple())),
            builder.call(builder.field(use("output"), "extend"), sub_slice),
            kit.return_(builder.call_method_no_argument(use("output"), "move")),
        ]
    elif base == "bool":
        statements.append(
            kit.return_(
                kit.not_equal(builder.call(builder.field(use("bytes"), "at"), use("at")), kit.number(0, "type_u8"))
            )
        )
    elif base == "u32":
        statements += [
            builder.let("wide", kit.wrap(raw, "type_i64")),
            kit.if_(
                kit.or_(kit.less(use("wide"), i64(0)), kit.greater(use("wide"), i64(4294967295))),
                generator.throw_at("range"),
            ),
            kit.return_(kit.wrap(use("wide"), "type_u32")),
        ]
    elif base == "time":
        decoded = generator.call(
            "jiff_from_microsecond", kit.add(kit.wrap(raw, "type_i64"), i64(POSTGRES_EPOCH_MICROSECONDS))
        )
        statements.append(
            builder.match_of(
                decoded,
                "__timestamp",
                None,
                ("ok", kit.return_(use("__timestamp"))),
                ("err", generator.throw_at("range")),
            )
        )
    elif base == "fixed":
        timestamp = generator.call("get_time", use("bytes"), use("at"), use("count"), use("sql"), use("column"))
        offset = builder.module_builder.as_(
            builder.record(entry("seconds", kit.number(0, "type_i32"))), generator.lower_use("type_offset")
        )
        statements.append(
            kit.return_(
                builder.module_builder.as_(
                    builder.record(entry("timestamp", timestamp), entry("offset", offset)),
                    generator.lower_use("type_fixed"),
                )
            )
        )
    elif base in ("f32", "f64"):
        unsigned = "u32" if base == "f32" else "u64"
        scratch_statements, pointer_as = _scratch(generator, unsigned)
        statements += [
            *scratch_statements,
            builder.module_builder.set(
                pointer_at(builder, use("__scratch_pointer"), builder.number(0)), kit.wrap(raw, "type_" + unsigned)
            ),
            builder.let("__float", pointer_at(builder, pointer_as(base), builder.number(0))),
            kit.return_(builder.module_builder.as_(use("__float"), generator.lower_use("type_" + base))),
        ]
    else:
        statements.append(kit.return_(kit.wrap(raw, BASES[base][0])))
    return builder.sequence(*statements)


def _element_put(generator, buffer, element):
    """Statements: the array element `element` (its length, then its bytes) pushed onto `buffer`."""
    builder = generator.builder
    return [
        builder.let("__element_bytes", generator.call("postgres_buffer_new", builder.tuple())),
        generator.call("base_put", builder.use("__element_bytes"), element),
        generator.big_endian_put(
            buffer, generator.kit.wrap(builder.field(builder.use("__element_bytes"), "len"), "type_u64"), 4
        ),
        builder.call(
            builder.field(buffer, "extend"),
            builder.call(builder.field(builder.use("__element_bytes"), "slice"), builder.tuple()),
        ),
    ]


def _encode_body(generator, shape):
    """The body of `encode_<shape><base>(value)` in `base_codecs`: the parameter `value` as a `Column`."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    buffer = use("buffer")
    new_buffer = builder.let("buffer", generator.call("postgres_buffer_new", builder.tuple()))
    done = kit.return_(generator.call("postgres_column_value", builder.call_method_no_argument(buffer, "move")))
    if shape == "":
        return builder.sequence(new_buffer, generator.call("base_put", buffer, use("value")), done)
    if shape == "opt_":
        return builder.match_of(
            use("value"),
            "some_value",
            None,
            ("none", kit.return_(generator.call("postgres_column_null", builder.tuple()))),
            ("some", builder.sequence(new_buffer, generator.call("base_put", buffer, use("some_value")), done)),
        )
    element = builder.call(builder.field(use("value"), "at"), use("i"))
    if shape == "arr_":
        put_element = builder.sequence(*_element_put(generator, buffer, element))
    else:
        put_element = builder.match_of(
            element,
            "element_value",
            None,
            ("none", generator.big_endian_put(buffer, kit.number(4294967295, "type_u64"), 4)),
            ("some", builder.sequence(*_element_put(generator, buffer, use("element_value")))),
        )

    def u64(value):
        return kit.number(value, "type_u64")

    element_oid = kit.number(builder.lower(use("base_oid")), "type_u64")
    return builder.sequence(
        new_buffer,
        builder.let("count", builder.field(use("value"), "len")),
        # an empty array: no dimensions
        kit.if_(
            kit.equal(use("count"), generator.usize(0)),
            generator.big_endian_put(buffer, u64(0), 4),
            generator.big_endian_put(buffer, u64(0), 4),
            generator.big_endian_put(buffer, element_oid, 4),
            done,
        ),
        # one dimension (the has-null flag 0: the server derives it), its size and lower bound 1, the elements
        *[
            generator.big_endian_put(buffer, value, 4)
            for value in [u64(1), u64(0), element_oid, kit.wrap(use("count"), "type_u64"), u64(1)]
        ],
        builder.let("i", generator.usize(0)),
        kit.loop(
            "loop",
            kit.if_(kit.equal(use("i"), use("count")), kit.break_("loop")),
            put_element,
            kit.set(use("i"), kit.add(use("i"), generator.usize(1))),
        ),
        done,
    )


def _decode_array(generator, shape, get):
    """The decoding of an array column (`column_value`, its bytes) into a vec."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    byte_length = use("byte_length")

    def i32(value):
        return kit.number(value, "type_i32")

    def i32_at(at):
        return kit.wrap(generator.big_endian_get(use("column_value"), at, generator.usize(4)), "type_i32")

    if shape == "arr_opt_":

        def some(value):
            return generator.call("base_option_some", value)

        element_null = builder.call(
            builder.field(use("out"), "push"), generator.call("base_option_none", builder.tuple())
        )
    else:

        def some(value):
            return value

        element_null = generator.throw_at("null")
    return builder.sequence(
        builder.let("byte_length", builder.field(use("column_value"), "len")),
        kit.if_(kit.less(byte_length, generator.usize(12)), generator.throw_at("array")),
        builder.let("dimensions", i32_at(generator.usize(0))),
        builder.let("element_oid", i32_at(generator.usize(8))),
        builder.let(
            "out", generator.call("base_vec_option_new" if shape == "arr_opt_" else "base_vec_new", builder.tuple())
        ),
        kit.if_(kit.equal(use("dimensions"), i32(0)), kit.return_(builder.call_method_no_argument(use("out"), "move"))),
        kit.if_(
            kit.or_(kit.not_equal(use("dimensions"), i32(1)), kit.less(byte_length, generator.usize(20))),
            generator.throw_at("array"),
        ),
        kit.if_(
            builder.not_(generator.call("base_accepts", use("element_oid"))),
            generator.throw_at("oid", oid=use("element_oid")),
        ),
        builder.let("element_count", i32_at(generator.usize(12))),
        kit.if_(kit.less(use("element_count"), i32(0)), generator.throw_at("array")),
        builder.let("count", kit.wrap(use("element_count"), "type_usize")),
        builder.let("position", generator.usize(20)),
        builder.let("element_index", generator.usize(0)),
        kit.loop(
            "loop",
            kit.if_(kit.equal(use("element_index"), use("count")), kit.break_("loop")),
            kit.if_(
                kit.greater(kit.add(use("position"), generator.usize(4)), byte_length), generator.throw_at("array")
            ),
            builder.let("element_length", i32_at(use("position"))),
            kit.set(use("position"), kit.add(use("position"), generator.usize(4))),
            kit.if_else(
                kit.equal(use("element_length"), i32(-1)),
                element_null,
                builder.sequence(
                    kit.if_(kit.less(use("element_length"), i32(0)), generator.throw_at("array")),
                    builder.let("length", kit.wrap(use("element_length"), "type_usize")),
                    kit.if_(
                        kit.greater(kit.add(use("position"), use("length")), byte_length), generator.throw_at("array")
                    ),
                    builder.call(builder.field(use("out"), "push"), some(get(use("position"), use("length")))),
                    kit.set(use("position"), kit.add(use("position"), use("length"))),
                ),
            ),
            kit.set(use("element_index"), kit.add(use("element_index"), generator.usize(1))),
        ),
        kit.return_(builder.call_method_no_argument(use("out"), "move")),
    )


def _decode_body(generator, shape):
    """The body of `decode_<shape><base>(result, row, column, sql)` in `base_codecs`: column `column` of row `row` of
    the result `result` (of the query `sql`)."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use

    def get(at, value):
        return generator.call("base_get", use("column_value"), at, value, use("sql"), use("column"))

    accepts = "base_accepts_array" if shape.startswith("arr") else "base_accepts"
    column = builder.call(
        builder.field(
            builder.field(
                builder.call(builder.field(builder.field(use("result"), "rows"), "at"), use("row")), "columns"
            ),
            "at",
        ),
        use("column"),
    )
    null = (
        kit.return_(generator.call("base_option_none", builder.tuple()))
        if shape == "opt_"
        else generator.throw_at("null")
    )
    whole = get(generator.usize(0), builder.field(use("column_value"), "len"))
    value = {
        "": lambda: kit.return_(whole),
        "opt_": lambda: kit.return_(generator.call("base_option_some", whole)),
        "arr_": lambda: _decode_array(generator, shape, get),
        "arr_opt_": lambda: _decode_array(generator, shape, get),
    }[shape]()
    return builder.sequence(
        builder.let(
            "field_type",
            builder.field(
                builder.call(builder.field(builder.field(use("result"), "fields"), "at"), use("column")), "type_oid"
            ),
        ),
        kit.if_(
            builder.not_(generator.call(accepts, use("field_type"))),
            generator.throw_at("oid", oid=use("field_type")),
        ),
        builder.match_of(column, "column_value", None, ("null", null), ("value", value)),
    )


def _base_codecs_body(builder):
    """`base_codecs(BASE_CODECS_SPEC record)` (a host function the dynamic record's body calls per base): the encoder
    and decoder dependencies of the base's four shapes, the record of their codecs by `SHAPE_KEYS`."""
    generator = _Generator(builder)
    use = builder.use
    statements = [builder.let("lib", builder.lower(use("lib")))]
    for name in ["i32", "u64", "usize"]:
        statements.append(builder.let("type_" + name, builder.field(use("lib"), name)))
    for name, _ in BASE_CODECS_SPEC:
        statements.append(builder.let(name, argument(builder, name)))
    codecs = []
    for shape in SHAPES:
        parameter, result = {
            "": ("base_parameter_type", "base_value_type"),
            "opt_": ("base_option_parameter", "base_option_type"),
            "arr_": ("base_vec_ref", "base_vec_type"),
            "arr_opt_": ("base_vec_option_ref", "base_vec_option_type"),
        }[shape]
        for direction, parameters, return_type, body_ in [
            ("encode_", [("value", parameter)], "postgres_type_Column", _encode_body(generator, shape)),
            (
                "decode_",
                [
                    ("result", "result_ref"),
                    ("row", "type_usize"),
                    ("column", "type_usize"),
                    ("sql", "postgres_buffer_ref"),
                ],
                result,
                _decode_body(generator, shape),
            ),
        ]:
            _dependency(
                builder,
                statements,
                direction + SHAPE_KEYS[shape],
                parameters,
                return_type,
                body_,
                symbol=builder.concatenate(builder.string("good_ormning_pg_uv_" + direction + shape), use("base_name")),
            )
        oid = "base_array_oid" if shape.startswith("arr") else "base_oid"
        fields = [
            ("parameter", use(parameter)),
            ("result", use(result)),
            ("encode", use("encode_" + SHAPE_KEYS[shape])),
            ("decode", use("decode_" + SHAPE_KEYS[shape])),
            ("oid", use(oid)),
        ]
        codecs.append(entry(SHAPE_KEYS[shape], builder.record(*[entry(key, value) for key, value in fields])))
    statements.append(builder.return_(builder.record(*codecs)))
    return statements


def _library_type(builder, binding, factory, factory_argument):
    return builder.let(binding, builder.call(builder.field(builder.use("lib"), factory), factory_argument))


def _dynamic_body(builder):
    """`dynamic(postgres)`: the host statements and the names of the record it yields."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    statements = [builder.let(name, builder.lower(builder.use(name))) for name in [*IMPORTS, "base_codecs"]]
    statements += const_argument(
        builder, LABEL + ".dynamic", argument(builder, "argument"), ("record", POSTGRES_SPEC), "postgres", "postgres"
    )
    for name, _ in POSTGRES_SPEC:
        statements.append(builder.let("postgres_" + name, builder.field(use("postgres"), name)))
    statements.append(
        builder.let("postgres_query_parameters_call", builder.field(use("postgres_query_parameters"), "call"))
    )
    for name in PRIMITIVES:
        statements.append(builder.let("type_" + name, builder.field(use("lib"), name)))
    for name in ["u32", "u64", "f32", "f64"]:
        statements.append(_library_type(builder, "type_pointer_" + name, "pointer", use("type_" + name)))
    statements.append(builder.let("pointer_cast", builder.field(use("lib"), "pointer_cast")))
    scratch_field = builder.call(
        builder.field(use("lib"), "field"),
        builder.record(entry("key", builder.string("word")), entry("type", use("type_i64"))),
    )
    statements.append(
        _library_type(
            builder,
            "type_scratch",
            "struct",
            builder.record(
                entry("name", builder.string("good_ormning_pg_uv.scratch")),
                entry("fields", builder.tuple(scratch_field)),
            ),
        )
    )
    for jiff_binding, export in JIFF_PARTS.items():
        statements.append(builder.let(jiff_binding, builder.field(use("jiff"), export)))
    statements.append(
        _library_type(
            builder,
            "type_fixed",
            "record",
            builder.record(entry("timestamp", use("type_time")), entry("offset", use("type_offset"))),
        )
    )
    statements.append(
        builder.let(
            "result_ref",
            builder.call(
                builder.field(use("lifetimes"), "ref"),
                builder.record(
                    entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", use("postgres_result"))
                ),
            ),
        )
    )
    # the error
    statements.append(
        builder.let(
            "error_declaration",
            builder.call(
                builder.field(use("union"), "declare"), builder.tuple(*[builder.string(kind) for kind in ERROR_KINDS])
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        statements.append(
            _library_type(
                builder,
                "error_payload_" + kind,
                "record",
                builder.record(*[entry(name, use(type_binding)) for name, type_binding in fields]),
            )
        )
        payloads.append(entry(kind, use("error_payload_" + kind)))
    union_implementation = builder.record(
        entry("union", builder.field(use("error_declaration"), "raw")), entry("payloads", builder.record(*payloads))
    )
    statements.append(
        builder.let(
            "error_implementation", builder.call(builder.field(use("union"), "implement"), union_implementation)
        )
    )
    statements.append(builder.let("error", builder.field(use("error_implementation"), "type")))
    for kind in ERROR_KINDS:
        statements.append(
            builder.let(
                "error_" + kind,
                builder.call(
                    builder.field(builder.field(use("error_implementation"), "make"), "get"), builder.string(kind)
                ),
            )
        )
    for sql_binding, text in STATIC_SQL:
        statements.append(
            _c_string(builder, sql_binding, builder.string("good_ormning_pg_uv_" + sql_binding), builder.string(text))
        )
    # the types of each base: its value, parameter, option and vecs
    for base, (value_type, owned, *_rest) in BASES.items():
        statements.append(builder.let("value_type_" + base, use(value_type)))
        statements.append(
            builder.let("parameter_type_" + base, use("postgres_buffer_ref") if owned else use(value_type))
        )
        statements.append(
            builder.let("option_" + base, builder.call(builder.field(use("option"), "type"), use(value_type)))
        )
        statements.append(builder.let("vec_" + base, builder.call(builder.field(use("vec"), "type"), use(value_type))))
        statements.append(
            builder.let(
                "vec_option_" + base,
                builder.call(builder.field(use("vec"), "type"), builder.field(use("option_" + base), "type")),
            )
        )
        for part in ["type", "ref", "some", "none"]:
            statements.append(builder.let(f"option_{base}_{part}", builder.field(use("option_" + base), part)))
        for vec_prefix in ["vec_", "vec_option_"]:
            for part in ["type", "ref", "new"]:
                statements.append(
                    builder.let(f"{vec_prefix}{base}_{part}", builder.field(use(vec_prefix + base), part))
                )
    statements.append(builder.let("i64_some", use("option_i64_some")))
    statements.append(builder.let("i64_none", use("option_i64_none")))
    copied = builder.call(
        builder.field(use("output"), "extend"), builder.call(builder.field(use("source"), "slice"), builder.tuple())
    )
    new_output = builder.let("output", generator.call("postgres_buffer_new", builder.tuple()))
    _dependency(
        builder,
        statements,
        "text_copy",
        [("source", "postgres_buffer_ref")],
        "postgres_buffer",
        builder.sequence(new_output, copied, kit.return_(builder.call_method_no_argument(use("output"), "move"))),
    )
    step = kit.set(use("i"), kit.add(use("i"), generator.usize(1)))
    byte = kit.wrap(builder.call(builder.field(use("bytes"), "at"), kit.add(use("at"), use("i"))), "type_u64")
    _dependency(
        builder,
        statements,
        "big_endian_get",
        [("bytes", "postgres_buffer_ref"), ("at", "type_usize"), ("count", "type_usize")],
        "type_u64",
        builder.sequence(
            builder.let("result", kit.number(0, "type_u64")),
            builder.let("i", generator.usize(0)),
            kit.loop(
                "loop",
                kit.if_(kit.equal(use("i"), use("count")), kit.break_("loop")),
                kit.set(use("result"), kit.or_(kit.shift_left(use("result"), kit.number(8, "type_u64")), byte)),
                step,
            ),
            kit.return_(use("result")),
        ),
    )
    _dependency(
        builder,
        statements,
        "big_endian_put",
        [("buffer", "postgres_buffer_mut"), ("value", "type_u64"), ("count", "type_usize")],
        "type_void",
        builder.sequence(
            builder.let("i", generator.usize(0)),
            kit.loop(
                "loop",
                kit.if_(kit.equal(use("i"), use("count")), kit.break_("loop")),
                builder.let(
                    "shift",
                    kit.wrap(
                        kit.multiply(
                            kit.subtract(kit.subtract(use("count"), use("i")), generator.usize(1)), generator.usize(8)
                        ),
                        "type_u64",
                    ),
                ),
                builder.call(
                    builder.field(use("buffer"), "push"),
                    kit.wrap(kit.shift_right_unsigned(use("value"), use("shift")), "type_u8"),
                ),
                step,
            ),
        ),
    )
    # run((c, sql, oids, cols)): one statement through the extended protocol, a client failure thrown as `client`
    caught = generator.throw(
        "client",
        sql=generator.call("text_copy", use("sql")),
        error=builder.call_method_no_argument(use("__postgres_error"), "move"),
    )
    _dependency(
        builder,
        statements,
        "run",
        [
            ("connection", "postgres_connection_mut"),
            ("sql", "postgres_buffer_ref"),
            ("oids", "postgres_oids_ref"),
            ("columns", "postgres_columns_ref"),
        ],
        "postgres_result",
        builder.sequence(
            builder.module_builder.try_catch_finally(
                builder.return_(
                    generator.await_(
                        "postgres_query_parameters_call", use("connection"), use("sql"), use("oids"), use("columns")
                    )
                ),
                ("__postgres_error", generator.lower_use("postgres_error"), caught),
                None,
            ),
        ),
        coroutine=True,
    )
    codecs = []
    for base in BASES:
        _dependency(
            builder,
            statements,
            "put_" + base,
            [("output", "postgres_buffer_mut"), ("value", "parameter_type_" + base)],
            "type_void",
            _put_body(generator, base),
        )
        get_parameters = [
            ("bytes", "postgres_buffer_ref"),
            ("at", "type_usize"),
            ("count", "type_usize"),
            ("sql", "postgres_buffer_ref"),
            ("column", "type_usize"),
        ]
        _dependency(
            builder, statements, "get_" + base, get_parameters, "value_type_" + base, _get_body(generator, base)
        )
        for accepts, oids in [("accepts_", BASES[base][4]), ("accepts_array_", BASES[base][5])]:
            _dependency(
                builder,
                statements,
                accepts + base,
                [("oid", "type_i32")],
                "type_i1",
                kit.return_(generator.equals_any(use("oid"), oids)),
            )
        owned = BASES[base][1]

        def constructor(name, owned=owned):
            """An option or vec constructor as `base_codecs` takes it (a lowering wrapper's data): an owned element's
            is a wrapper value."""
            return wrapper_data(builder, use(name)) if owned else use(name)

        base_fields = {
            "base_name": builder.string(base),
            "base_oid": builder.int_of(BASES[base][2]),
            "base_array_oid": builder.int_of(BASES[base][3]),
            "base_put": use("put_" + base),
            "base_get": use("get_" + base),
            "base_accepts": use("accepts_" + base),
            "base_accepts_array": use("accepts_array_" + base),
            "base_parameter_type": use("parameter_type_" + base),
            "base_value_type": use("value_type_" + base),
            "base_option_parameter": use(f"option_{base}_ref" if owned else f"option_{base}_type"),
            "base_option_type": use(f"option_{base}_type"),
            "base_option_some": constructor(f"option_{base}_some"),
            "base_option_none": constructor(f"option_{base}_none"),
            "base_vec_ref": use(f"vec_{base}_ref"),
            "base_vec_type": use(f"vec_{base}_type"),
            "base_vec_new": constructor(f"vec_{base}_new"),
            "base_vec_option_ref": use(f"vec_option_{base}_ref"),
            "base_vec_option_type": use(f"vec_option_{base}_type"),
            "base_vec_option_new": constructor(f"vec_option_{base}_new"),
        }
        statements.append(
            builder.let(
                "codecs_" + base,
                builder.call(
                    use("base_codecs"),
                    builder.record(
                        *[
                            entry(name, base_fields[name] if name in base_fields else use(name))
                            for name, _ in BASE_CODECS_SPEC
                        ]
                    ),
                ),
            )
        )
        for shape in SHAPES:
            codecs.append(entry(shape + base, builder.field(use("codecs_" + base), SHAPE_KEYS[shape])))
    statements.append(builder.let("codecs", builder.record(*codecs)))
    return statements, [name for name, _ in DYNAMIC_SPEC]


def _lets(builder):
    """The start of a function body making coroutines: the imports lowered in, the primitive types (`type_<name>`)."""
    statements = [builder.let(name, builder.lower(builder.use(name))) for name in IMPORTS]
    for name in PRIMITIVES:
        statements.append(builder.let("type_" + name, builder.field(builder.use("lib"), name)))
    # tasks.Io's awaits name the target `llvm`
    statements.append(builder.let("llvm", builder.use("lib")))
    return statements


def _dynamic_members(builder):
    """The dynamic record `given_dynamic`'s members bound by name (`codecs`: the host map of codecs by name)."""
    use = builder.use
    statements = [builder.let(name, builder.field(use("given_dynamic"), name)) for name, _ in DYNAMIC_SPEC]
    statements.append(builder.let("run_call", builder.field(use("run"), "call")))
    return statements


def _push_stage(builder, list_name, expr):
    return builder.push(builder.use(list_name), builder.stage(expr))


def _key_of(builder, text):
    return builder.module_builder.as_(text, builder.module_builder.types_constkey())


def _c_string(builder, binding, name, text):
    """Host statement: the text dependency `binding` (`name`, `text` host strings)."""
    return builder.let(
        binding,
        builder.call(
            builder.field(builder.use("lib"), "c_string_dependency"),
            builder.record(entry("name", name), entry("text", text)),
        ),
    )


def _host_function_type(builder, parameters, return_type):
    """Host expression: the throwing function type over the host list of parameter types `parameters`."""
    use = builder.use
    return builder.call(
        builder.field(use("lib"), "host_function_throws"),
        builder.record(
            entry("parameters", parameters), entry("return_type", return_type), entry("throws", use("error"))
        ),
    )


def _sequence_expression(builder, statements):
    """Host expression: the staged sequence of the host list of staged statements `statements` (at `loc(builder)`)."""
    return builder.call(
        builder.eval_builtin("expr_seq"),
        builder.record(
            entry("loc", loc(builder)),
            entry("exprs", builder.use(statements)),
            entry("return_stop", builder.boolean(True)),
        ),
    )


def _host_dependency(builder, binding, factory, name, parameters, type_, body_):
    """Host statement: the dependency `binding` made by the llvm module's `factory` (host values throughout)."""
    fields = builder.record(
        entry("name", name), entry("parameters", parameters), entry("type", type_), entry("body", body_)
    )
    return builder.let(binding, builder.call(builder.field(builder.use("lib"), factory), fields))


def _strings(builder, *items):
    return builder.list_new(builder.module_builder.types_string(), *items)


def _types(builder, *items):
    return builder.list_new(builder.module_builder.eval_type(), *items)


def _fail(builder, label, message):
    """Host statement: the const function's error result `<label>: <message>`."""
    return return_method(
        builder, error_code_value(builder, loc(builder), builder.concatenate(builder.string(label + ": "), message))
    )


def _codec_key(builder, type_):
    """Host expression: the codec name of the good-ormning type `type_` (a `type` record `{arr, opt, type: {custom,
    type: type_prim}}`): `<shape><base>`, the base by the prim variant, the shape by the `arr`/`opt` flags."""
    base = builder.match_of(
        builder.field(type_, "type", "type"),
        "__primitive",
        None,
        *[(primitive, builder.string_constant(codec_base)) for primitive, codec_base in PRIMITIVE_BASES.items()],
    )
    shape = builder.if_else(
        builder.field(type_, "arr"),
        builder.if_else(
            builder.field(type_, "opt"), builder.string_constant("arr_opt_"), builder.string_constant("arr_")
        ),
        builder.if_else(builder.field(type_, "opt"), builder.string_constant("opt_"), builder.string_constant("")),
    )
    return builder.concatenate(shape, base)


def _query_arguments(builder, order):
    """Host statements binding `argument_names` to the names `parameter_<i>` of the built query `built`'s parameters in
    the order of the coroutine's arguments: sorted by the position of their names in `order` (a host list of names), the
    unlisted ones first (the crate's `arg_order`)."""
    use = builder.use

    def parameter_name(index):
        return builder.concatenate(builder.string("parameter_"), builder.to_string(index))

    listed_count = builder.foreach(
        order,
        "order_name",
        builder.if_only(
            builder.equal(use("order_name"), builder.field(use("parameter"), "name")),
            builder.increment(builder.field(use("listed"), "value")),
        ),
    )
    return [
        builder.let("argument_names", _strings(builder)),
        builder.let("argument_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            builder.field(use("built"), "args"),
            "parameter",
            builder.sequence(
                builder.let("listed", builder.record(entry("value", builder.int_of(0)))),
                listed_count,
                builder.if_only(
                    builder.equal(builder.field(use("listed"), "value"), builder.int_of(0)),
                    builder.push(use("argument_names"), parameter_name(builder.field(use("argument_index"), "value"))),
                ),
                builder.increment(builder.field(use("argument_index"), "value")),
            ),
        ),
        builder.foreach(
            order,
            "order_name",
            builder.sequence(
                builder.let("order_index", builder.record(entry("value", builder.int_of(0)))),
                builder.foreach(
                    builder.field(use("built"), "args"),
                    "parameter",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(use("order_name"), builder.field(use("parameter"), "name")),
                            builder.push(
                                use("argument_names"), parameter_name(builder.field(use("order_index"), "value"))
                            ),
                        ),
                        builder.increment(builder.field(use("order_index"), "value")),
                    ),
                ),
            ),
        ),
    ]


def _dynamic_given_body(builder):
    """`dynamic_given({xx, loc, argument})` (a host function `queries` parses its `dynamic` with): the eresult of the
    dynamic record's members (`DYNAMIC_SPEC`)."""
    result_type = builder.lower(builder.use("dynamic_given_type"))
    statements = const_argument(
        builder,
        LABEL + ".queries",
        argument(builder, "argument"),
        ("record", DYNAMIC_SPEC),
        "given_dynamic",
        "dynamic",
        fail_eresult(builder, result_type, loc(builder)),
    )
    return body(
        builder, *statements, return_method(builder, builder.eresult_ok(result_type, builder.use("given_dynamic")))
    )


def _queries_body(builder):
    """`queries({dynamic, queries})`: the host statements and the staged record of the coroutines."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    label = LABEL + ".queries"
    expression_type = builder.module_builder.types_expr()
    entry_type = builder.module_builder.builtin("types", "expr_record_entry")
    query_type = builder.lower(builder.field(use("good_ormning_pg"), "query_res", "type"))
    query_spec = (
        "record",
        [("query", ("object", query_type)), ("order", ("tuple", "string", builder.module_builder.types_string()))],
    )
    statements = _lets(builder)
    statements.append(builder.let("dynamic_given", builder.lower(use("dynamic_given"))))
    dynamic_spec = ("parsed", use("dynamic_given"), builder.lower(use("dynamic_given_type")))
    spec = ("record", [("dynamic", dynamic_spec), ("queries", ("map", query_spec))])
    statements += const_argument(builder, label, argument(builder, "argument"), spec, "given", "argument")
    statements += _dynamic_members(builder)

    def stage_push(expr):
        return _push_stage(builder, "statements", expr)

    def codec(codec_key):
        return builder.call_method(use("codecs"), "get", codec_key)

    def expression_entry(key, value):
        return builder.call(
            builder.eval_builtin("expr_record_entry"), builder.record(entry("key", key), entry("value", value))
        )

    def finish(return_type):
        """The query's coroutine `good_ormning_pg_uv_<name>` (parameters, the staged statements, result `return_type`)
        as its entry."""
        return builder.sequence(
            _host_dependency(
                builder,
                "coroutine",
                "coroutine_dependency",
                builder.concatenate(builder.string("good_ormning_pg_uv_"), use("query_name")),
                use("parameter_names"),
                _host_function_type(builder, use("parameter_types"), return_type),
                _sequence_expression(builder, "statements"),
            ),
            builder.push(
                use("entries"),
                expression_entry(
                    builder.stage(builder.lower(use("query_name"))), builder.stage(builder.lower(use("coroutine")))
                ),
            ),
        )

    sql = use("__sql")
    rows_length = builder.field(builder.field(use("__result"), "rows"), "len")

    def row_at(index):
        return generator.call("row_make", use("__result"), index, sql)

    column_index = kit.number(builder.lower(builder.field(use("output_index"), "value")), "type_usize")
    decode_call = builder.call(
        builder.lower(builder.field(use("output_codec"), "decode")),
        builder.tuple(use("result"), use("row"), column_index, use("sql")),
    )
    parameter_use = builder.module_builder.scope_use_key(builder.lower(_key_of(builder, use("parameter_name"))))

    # the row: one output and no `res_name` is the value itself, else a record by output name
    def record():
        return builder.if_else(
            builder.field(builder.field(use("built"), "res_name"), "is_some"),
            builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
            builder.not_(
                builder.equal(builder.field(builder.field(use("built"), "returns"), "len"), builder.int_of(1))
            ),
        )

    first_output = builder.call_method(builder.field(use("built"), "returns"), "get", builder.int_of(0))

    def row_lets():
        """Host statements binding `row_type` and `row_make(result, row, sql)` (the row of the result `result`), for a
        res count with rows."""
        return [
            builder.let("row_is_record", record()),
            builder.let(
                "row_type",
                builder.if_else(
                    use("row_is_record"),
                    builder.call(builder.field(use("lib"), "host_record"), use("row_members")),
                    builder.field(codec(_codec_key(builder, builder.field(first_output, "type"))), "result"),
                ),
            ),
            builder.let(
                "row_body",
                builder.if_else(
                    use("row_is_record"),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", use("row_entries"))),
                    ),
                    builder.field(builder.call_method(use("row_entries"), "get", builder.int_of(0)), "value"),
                ),
            ),
            _host_dependency(
                builder,
                "row_make",
                "function_dependency",
                builder.concatenate(builder.string("good_ormning_pg_uv_row_"), use("query_name")),
                _strings(builder, builder.string("result"), builder.string("row"), builder.string("sql")),
                _host_function_type(
                    builder,
                    _types(builder, use("result_ref"), use("type_usize"), use("postgres_buffer_ref")),
                    use("row_type"),
                ),
                use("row_body"),
            ),
        ]

    one = builder.sequence(
        stage_push(
            kit.if_(
                kit.not_equal(rows_length, generator.usize(1)),
                generator.throw("rows", sql=generator.call("text_copy", sql), count=rows_length),
            )
        ),
        stage_push(builder.return_(row_at(generator.usize(0)))),
        finish(use("row_type")),
    )
    maybe_one = builder.sequence(
        builder.let("row_option", builder.call(builder.field(use("option"), "type"), use("row_type"))),
        stage_push(
            builder.return_(
                builder.if_else(
                    kit.equal(rows_length, generator.usize(0)),
                    builder.call(builder.lower(builder.field(use("row_option"), "none")), builder.tuple()),
                    builder.call(builder.lower(builder.field(use("row_option"), "some")), row_at(generator.usize(0))),
                )
            )
        ),
        finish(builder.field(use("row_option"), "type")),
    )
    many = builder.sequence(
        builder.let("row_vec", builder.call(builder.field(use("vec"), "type"), use("row_type"))),
        stage_push(
            builder.let("__rows", builder.call(builder.lower(builder.field(use("row_vec"), "new")), builder.tuple()))
        ),
        stage_push(builder.let("__index", generator.usize(0))),
        stage_push(
            kit.loop(
                "rows_loop",
                kit.if_(kit.equal(use("__index"), rows_length), kit.break_("rows_loop")),
                builder.call(builder.field(use("__rows"), "push"), row_at(use("__index"))),
                kit.set(use("__index"), kit.add(use("__index"), generator.usize(1))),
            )
        ),
        stage_push(builder.return_(builder.call_method_no_argument(use("__rows"), "move"))),
        finish(builder.field(use("row_vec"), "type")),
    )
    ok_statements = [
        _c_string(
            builder,
            "c_string",
            builder.concatenate(builder.string("good_ormning_pg_uv_query_"), use("query_name")),
            builder.field(use("built"), "sql"),
        ),
        builder.let("parameter_types", _types(builder, use("postgres_connection_mut"))),
        builder.let("parameter_names", _strings(builder, builder.string("connection"))),
        builder.let("statements", builder.list_new(expression_type)),
        builder.let("parameter_index", builder.record(entry("value", builder.int_of(0)))),
        stage_push(builder.let("__sql", generator.owned_text("c_string"))),
        stage_push(builder.let("__oids", generator.call("postgres_oids_new", builder.tuple()))),
        stage_push(builder.let("__columns", generator.call("postgres_columns_new", builder.tuple()))),
        # the statement's parameters `parameter_0`.. ($1..): each its type oid and its binary value; the coroutine's
        # parameters are in the function's argument order (`argument_names`)
        builder.let(
            "parameter_types_by_name",
            builder.map_new(builder.module_builder.types_string(), builder.module_builder.eval_type()),
        ),
        builder.foreach(
            builder.field(use("built"), "args"),
            "parameter",
            builder.sequence(
                builder.let("codec", codec(_codec_key(builder, builder.field(use("parameter"), "type")))),
                builder.let(
                    "parameter_name",
                    builder.concatenate(
                        builder.string("parameter_"), builder.to_string(builder.field(use("parameter_index"), "value"))
                    ),
                ),
                builder.increment(builder.field(use("parameter_index"), "value")),
                builder.call_method(
                    use("parameter_types_by_name"),
                    "put",
                    builder.tuple(use("parameter_name"), builder.field(use("codec"), "parameter")),
                ),
                stage_push(
                    builder.call(
                        builder.field(use("__oids"), "push"),
                        builder.module_builder.as_(
                            builder.lower(builder.field(use("codec"), "oid")), generator.lower_use("type_i32")
                        ),
                    )
                ),
                stage_push(
                    builder.call(
                        builder.field(use("__columns"), "push"),
                        builder.call(builder.lower(builder.field(use("codec"), "encode")), parameter_use),
                    )
                ),
            ),
        ),
        *_query_arguments(builder, builder.field(use("query_input"), "order")),
        builder.foreach(
            use("argument_names"),
            "argument_name",
            builder.sequence(
                builder.push(use("parameter_names"), use("argument_name")),
                builder.push(
                    use("parameter_types"),
                    builder.call_method(use("parameter_types_by_name"), "get", use("argument_name")),
                ),
            ),
        ),
        stage_push(
            builder.let(
                "__result", generator.await_("run_call", use("connection"), sql, use("__oids"), use("__columns"))
            )
        ),
        # the outputs: each its decoder (`row_make(result, row, sql)` reads them)
        builder.let(
            "row_members", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
        ),
        builder.let("row_entries", builder.list_new(entry_type)),
        builder.let("output_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            builder.field(use("built"), "returns"),
            "output",
            builder.sequence(
                builder.let("output_codec", codec(_codec_key(builder, builder.field(use("output"), "type")))),
                builder.let("output_name", builder.field(use("output"), "name")),
                builder.call_method(
                    use("row_members"),
                    "put",
                    builder.tuple(_key_of(builder, use("output_name")), builder.field(use("output_codec"), "result")),
                ),
                builder.push(
                    use("row_entries"),
                    expression_entry(builder.stage(builder.lower(use("output_name"))), builder.stage(decode_call)),
                ),
                builder.increment(builder.field(use("output_index"), "value")),
            ),
        ),
        # the result staged by res count, then the coroutine of that result type (none: no result, no row; the
        # others share the row's lets, then many is what is left)
        builder.match_of(
            builder.field(use("built"), "res_count"),
            "__result_count",
            builder.sequence(
                *row_lets(),
                builder.match_of(
                    builder.field(use("built"), "res_count"),
                    "__result_count",
                    many,
                    ("one", one),
                    ("maybe_one", maybe_one),
                ),
            ),
            ("none", finish(use("type_void"))),
        ),
    ]
    failed_statement = _fail(
        builder, label, builder.concatenate(use("query_name"), builder.string(": "), builder.join(use("built"), "; "))
    )
    per_query = [
        builder.let("query_name", builder.field(use("query_entry"), "key")),
        builder.let("query_input", builder.field(use("query_entry"), "value")),
        builder.match_of(
            builder.field(use("query_input"), "query"),
            "built",
            None,
            ("ok", builder.sequence(*ok_statements)),
            ("err", failed_statement),
        ),
    ]
    statements.append(builder.let("entries", builder.list_new(entry_type)))
    statements.append(builder.foreach(use("given_queries"), "query_entry", builder.sequence(*per_query)))
    return statements, builder.call(
        builder.eval_builtin("expr_record"),
        builder.record(entry("loc", loc(builder)), entry("entries", use("entries"))),
    )


def _version_key(builder, number):
    """Host expression: the constkey `version_<number>` of the version number `number` (a host long): its variant's
    name."""
    return _key_of(builder, builder.concatenate(builder.string("version_"), builder.to_string(number)))


def _version_lets(builder, versions):
    """Host statements binding `version` to the type of the enumeration of the versions `versions` (a host list of
    good_ormning_pg.atz's `migration_version` records): enum_llvm.atz's `type` over the constant tuple of the keys
    `version_<N>` in the list's order (the keys staged into a tuple expression evaluated in the host's own context,
    `_host_lets`, the enumeration made the same way)."""
    use = builder.use
    keys_tuple = builder.call(
        builder.eval_builtin("expr_tuple"),
        builder.record(entry("loc", loc(builder)), entry("elements", use("version_keys"))),
    )
    made = builder.stage(
        builder.call(lower_times(builder, builder.field(use("enum"), "type"), 2), graft(builder, use("version_tuple")))
    )
    key = builder.stage(builder.lower(_version_key(builder, builder.field(use("migration_version"), "version"))))
    return [
        builder.let("version_keys", builder.list_new(builder.module_builder.types_expr())),
        builder.foreach(versions, "migration_version", builder.push(use("version_keys"), key)),
        builder.let(
            "version_tuple", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), keys_tuple))
        ),
        builder.let(
            "version_code_value", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), made))
        ),
        *const_argument(
            builder,
            LABEL + ".versions",
            use("version_code_value"),
            ("record", [("type", "type")]),
            "version_enumeration",
            fail=fail_module(builder),
        ),
        builder.let("version", builder.field(use("version_enumeration"), "type")),
    ]


def _migration_ok(builder, label, result):
    """Host expression: the `migration` record of the `migration_res` host value `result`; a failed build throws the
    function's compile error with the build's messages."""
    failed = module_fail(
        builder,
        loc(builder),
        builder.concatenate(builder.string(label + ": the migration: "), builder.join(builder.use("built"), "; ")),
    )
    return builder.match_of(result, "built", None, ("ok", builder.use("built")), ("err", failed))


def _versions_body(builder):
    """`versions(migration_res)` (a host function): its statements, returning the version enumeration's type."""
    use = builder.use
    statements = _lets(builder)
    statements.append(builder.let("given_migration", use("arg")))
    # the enumeration is made in the host's own context: a block of its own after the argument was read
    host_statements = _host_lets(builder)
    host_statements.append(
        builder.let("built_migration", _migration_ok(builder, LABEL + ".versions", use("given_migration")))
    )
    host_statements += _version_lets(builder, builder.field(use("built_migration"), "versions"))
    statements.append(
        builder.return_(
            builder.module_builder.labeled(
                "__host", builder.sequence(*host_statements, builder.module_builder.return_to("__host", use("version")))
            )
        )
    )
    return statements


def _host_lets(builder):
    """Host statements binding `arg` to the host's own `{xx, loc}` context (`xx(builder)`, `loc(builder)`: this module's
    location) in a host function's body making types or composing bodies: in a block of its own, after the function's
    argument (`arg` too) was read."""
    return [
        builder.let("host_location", builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))),
        builder.let(
            "arg", builder.record(entry("xx", dynamic_xx(builder)), entry("loc", builder.use("host_location")))
        ),
    ]


def _callback_check(builder, fail):
    """Host statement: the callback's declared type (`given_callback`, when some) is `(version,
    postgres_connection_mut) -> void throws error`, else `fail`."""
    use = builder.use
    host_xx = xx(builder)
    callback_parts = use("callback_parts")
    parameters = builder.field(callback_parts, "parameters")
    fits = and_bool(
        builder,
        builder.equal(builder.field(parameters, "len"), builder.int_of(2)),
        and_bool(
            builder,
            is_equal(builder, host_xx, builder.call_method(parameters, "get", builder.int_of(0)), use("version")),
            and_bool(
                builder,
                is_equal(
                    builder,
                    host_xx,
                    builder.call_method(parameters, "get", builder.int_of(1)),
                    use("postgres_connection_mut"),
                ),
                and_bool(
                    builder,
                    is_equal(builder, host_xx, builder.field(callback_parts, "return_type"), use("type_void")),
                    option_types_same(
                        builder,
                        host_xx,
                        builder.field(callback_parts, "throws"),
                        builder.option_some(builder.module_builder.eval_type(), use("error")),
                    ),
                ),
            ),
        ),
    )
    wanted = builder.concatenate(
        builder.string(" is not (version, connection) -> void throws the dynamic record's error, ("),
        type_description(builder, use("version")),
        builder.string(", "),
        type_description(builder, use("postgres_connection_mut")),
        builder.string(") -> void throws "),
        type_description(builder, use("error")),
    )
    return builder.match_of(
        use("given_callback"),
        "callback",
        None,
        (
            "some",
            builder.sequence(
                builder.let(
                    "callback_parts_option",
                    builder.call(
                        builder.field(use("lib"), "host_function_parts"),
                        builder.record(entry("xx", host_xx), entry("type", builder.field(use("callback"), "type"))),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(use("callback_parts_option"), "is_some")),
                    fail(builder.string("the callback is not a coroutine (its `type` is not a function type)")),
                ),
                builder.let("callback_parts", builder.field(use("callback_parts_option"), "value")),
                builder.if_only(
                    builder.not_(fits),
                    fail(
                        builder.concatenate(
                            builder.string("the callback's type "),
                            type_description(builder, builder.field(use("callback"), "type")),
                            wanted,
                        )
                    ),
                ),
            ),
        ),
        ("none", builder.sequence()),
    )


def _migration_body(builder):
    """`migration({dynamic, migration, version, callback})` (a host function): its statements, returning the host record
    `{migrate, get_schema_version}`."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    io = tasks.Io(builder, kit)
    label = LABEL + ".migration"
    expression_type = builder.module_builder.types_expr()
    statements = _lets(builder)
    statements += [
        builder.let("given_dynamic", argument(builder, "dynamic")),
        builder.let("given_migration", argument(builder, "migration")),
        builder.let("given_callback", argument(builder, "callback")),
    ]
    statements.append(builder.let("version", argument(builder, "version")))
    statements += _dynamic_members(builder)
    # the rest in a block of its own: `arg` is the host's own context there (the type checks, the composed bodies)
    host_statements = _host_lets(builder)

    def fail(message):
        return module_fail(builder, loc(builder), builder.concatenate(builder.string(label + ": "), message))

    def migration_field(name):
        return builder.field(use("built_migration"), name)

    version_number = builder.field(use("migration_version"), "version")
    newer = kit.less(use("database_version"), kit.number(builder.lower(version_number), "type_i64"))
    i64_encode = builder.lower(
        builder.field(builder.call_method(use("codecs"), "get", builder.string("i64")), "encode")
    )
    set_version = kit.if_(
        newer,
        builder.let("__version_text", generator.owned_text("sql_set")),
        builder.let("__version_oids", generator.call("postgres_oids_new", builder.tuple())),
        builder.call(builder.field(use("__version_oids"), "push"), kit.number(20, "type_i32")),
        builder.let("__version_columns", generator.call("postgres_columns_new", builder.tuple())),
        builder.call(
            builder.field(use("__version_columns"), "push"),
            builder.call(i64_encode, kit.number(builder.lower(version_number), "type_i64")),
        ),
        builder.let(
            "__version_result",
            generator.await_(
                "run_call", use("connection"), use("__version_text"), use("__version_oids"), use("__version_columns")
            ),
        ),
    )
    # the callback awaited in place on the version's variant (the enumeration's constant at the version's index, as
    # its constructors make it: a constant integer in range) and the connection (lent for the await)
    variant = builder.module_builder.as_(
        builder.lower(builder.field(use("version_index"), "value")), builder.lower(use("version"))
    )
    callback_call = builder.call(
        builder.lower(builder.field(use("callback"), "call")), builder.tuple(variant, use("connection"))
    )
    latest = kit.number(builder.lower(builder.field(use("latest"), "value")), "type_i64")
    host_statements += [
        builder.let("built_migration", _migration_ok(builder, label, use("given_migration"))),
        _callback_check(builder, fail),
        *[
            _c_string(
                builder,
                "sql_" + statement_name,
                builder.string("good_ormning_pg_uv_migration_" + statement_name),
                migration_field(statement_name),
            )
            for statement_name in ["lock", "unlock", "get_version", "set_version"]
        ],
        builder.let("sql_set", use("sql_set_version")),
        builder.let("sql_get", use("sql_get_version")),
        # the init statements (both coroutines start with them)
        builder.let("inits", builder.list_new(expression_type)),
        builder.let("init_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            migration_field("initialize"),
            "init_statement",
            builder.sequence(
                _c_string(
                    builder,
                    "c_string",
                    builder.concatenate(
                        builder.string("good_ormning_pg_uv_migration_init_"),
                        builder.to_string(builder.field(use("init_index"), "value")),
                    ),
                    use("init_statement"),
                ),
                builder.increment(builder.field(use("init_index"), "value")),
                _push_stage(builder, "inits", builder.let("__init_text", generator.owned_text("c_string"))),
                _push_stage(builder, "inits", builder.let("__init_result", generator.execute("__init_text"))),
            ),
        ),
        # the steps over the database's version `database_version`: per newer version, its statements, the version set,
        # the callback
        builder.let("steps", builder.list_new(expression_type)),
        builder.let(
            "latest",
            builder.record(
                entry("value", builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()))
            ),
        ),
        builder.let("version_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            migration_field("versions"),
            "migration_version",
            builder.sequence(
                builder.module_builder.set(builder.field(use("latest"), "value"), version_number),
                builder.let("statement_index", builder.record(entry("value", builder.int_of(0)))),
                builder.foreach(
                    builder.field(use("migration_version"), "statements"),
                    "statement",
                    builder.sequence(
                        _c_string(
                            builder,
                            "c_string",
                            builder.concatenate(
                                builder.string("good_ormning_pg_uv_migration_"),
                                builder.to_string(version_number),
                                builder.string("_"),
                                builder.to_string(builder.field(use("statement_index"), "value")),
                            ),
                            use("statement"),
                        ),
                        builder.increment(builder.field(use("statement_index"), "value")),
                        _push_stage(
                            builder,
                            "steps",
                            kit.if_(
                                newer,
                                builder.let("__step_text", generator.owned_text("c_string")),
                                builder.let("__step_result", generator.execute("__step_text")),
                            ),
                        ),
                    ),
                ),
                _push_stage(builder, "steps", set_version),
                builder.match_of(
                    use("given_callback"),
                    "callback",
                    None,
                    ("some", _push_stage(builder, "steps", kit.if_(newer, callback_call))),
                    ("none", builder.sequence()),
                ),
                builder.increment(builder.field(use("version_index"), "value")),
            ),
        ),
        _host_dependency(
            builder,
            "steps_coroutine",
            "coroutine_dependency",
            builder.string("good_ormning_pg_uv_migrate_steps"),
            _strings(builder, builder.string("connection"), builder.string("database_version")),
            _host_function_type(
                builder, _types(builder, use("postgres_connection_mut"), use("type_i64")), use("type_void")
            ),
            _sequence_expression(builder, "steps"),
        ),
    ]
    # migrate(connection): the init statements, then the crate's locked loop

    def rolled_back(body_):
        """`body_` (a statement or value) inside the transaction: a failure in it sends `rollback`, then is rethrown
        (what tokio's `Transaction` drop does when `?` leaves)."""
        return builder.module_builder.try_catch_finally(
            body_,
            (
                "__migration_error",
                generator.lower_use("error"),
                builder.sequence(
                    *generator.run_text("sql_rollback", "__rollback_result"),
                    builder.call(
                        builder.lower(builder.field(use("lib"), "throw")),
                        builder.call_method_no_argument(use("__migration_error"), "move"),
                    ),
                ),
            ),
            None,
        )

    lock_loop = kit.loop(
        "lock_loop",
        *generator.run_text("sql_begin", "__begin"),
        builder.let("__lock_text", generator.owned_text("sql_lock")),
        builder.let("__lock", rolled_back(generator.execute("__lock_text"))),
        kit.if_(
            kit.equal(builder.field(builder.field(use("__lock"), "rows"), "len"), generator.usize(0)),
            *generator.run_text("sql_rollback", "__rollback"),
            builder.let("__stream_loop", io.executor_call("stream_loop", builder.field(use("connection"), "stream"))),
            builder.let(
                "__wait",
                io.await_operation(
                    io.executor_call("sleep", use("__stream_loop"), kit.number(RETRY_MILLISECONDS, "type_u64"))
                ),
            ),
            kit.continue_("lock_loop"),
        ),
        rolled_back(
            builder.sequence(
                builder.let("__version", generator.decode_i64("__lock", "__lock_text")),
                kit.if_(
                    kit.greater(use("__version"), latest),
                    generator.throw("version", latest=latest, found=use("__version")),
                ),
                builder.call(
                    builder.lower(builder.field(use("steps_coroutine"), "call")),
                    builder.tuple(use("connection"), use("__version")),
                ),
                *generator.run_text("sql_unlock", "__unlock"),
                *generator.run_text("sql_commit", "__commit"),
                builder.sequence(),
            )
        ),
        kit.break_("lock_loop"),
    )
    none = generator.call("i64_none", builder.tuple())
    get_version = builder.return_(
        builder.module_builder.labeled(
            "get_version_block",
            builder.sequence(
                *generator.run_text("sql_get", "__get_version"),
                kit.if_(
                    kit.equal(builder.field(builder.field(use("__get_version"), "rows"), "len"), generator.usize(0)),
                    builder.module_builder.return_to("get_version_block", none),
                ),
                builder.let("__found_version", generator.decode_i64("__get_version", "__get_version_text")),
                builder.module_builder.return_to(
                    "get_version_block",
                    builder.if_else(
                        kit.equal(use("__found_version"), kit.number(-1, "type_i64")),
                        none,
                        generator.call("i64_some", use("__found_version")),
                    ),
                ),
            ),
        )
    )
    for name, last, return_type in [
        ("migrate", lock_loop, use("type_void")),
        (
            "get_schema_version",
            get_version,
            builder.field(builder.call(builder.field(use("option"), "type"), use("type_i64")), "type"),
        ),
    ]:
        host_statements += [
            builder.let("body_" + name, builder.list_new(expression_type)),
            builder.foreach(use("inits"), "init_expression", builder.push(use("body_" + name), use("init_expression"))),
            _push_stage(builder, "body_" + name, last),
            _host_dependency(
                builder,
                name,
                "coroutine_dependency",
                builder.string("good_ormning_pg_uv_" + name),
                _strings(builder, builder.string("connection")),
                _host_function_type(builder, _types(builder, use("postgres_connection_mut")), return_type),
                _sequence_expression(builder, "body_" + name),
            ),
        ]
    made = builder.record(entry("migrate", use("migrate")), entry("get_schema_version", use("get_schema_version")))
    statements.append(
        builder.return_(
            builder.module_builder.labeled(
                "__host", builder.sequence(*host_statements, builder.module_builder.return_to("__host", made))
            )
        )
    )
    return statements


def const_function(builder, top, label, name, statements, staged):
    """The const function `name` (`label` its qualified name; its binding `<name>_definition`, in the definition set
    `definer`) over the host statements `statements`, yielding the constant `staged` evaluates to; it declares the
    module-level exception type (the dependencies' misuse)."""
    top.append(
        builder.let(
            name + "_definition", builder.call_method(builder.use("definer"), "const_func", builder.string(label))
        )
    )
    result = return_method(
        builder,
        ok_code_value(
            builder, unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), staged))
        ),
    )
    top.append(
        builder.call_method(
            builder.use(name + "_definition"),
            "impl",
            builder.record(
                entry("impl_body", builder.stage(body(builder, *statements, result))),
                entry("exception_type", builder.option_type_some(errors_type(builder))),
                entry("description", builder.option_none(builder.module_builder.types_string())),
            ),
        )
    )


def module(builder):
    top = []
    _TARGET.imports(builder, top, libraries=("vec", "option", "union", "enum", "jiff"))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("executor", builder.import_local("executor", "executor_uv.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("type_u8", builder.field(builder.use("lib"), "u8")))
    tasks.bind_text(builder, top)
    top.append(builder.let("good_ormning_pg", builder.import_local("good_ormning_pg", pg.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    set_function(
        builder,
        top,
        LABEL,
        "base_codecs",
        spec_type(builder, ("record", BASE_CODECS_SPEC)),
        bound_type(builder, ("record", [(SHAPE_KEYS[shape], CODEC_SPEC) for shape in SHAPES])),
        builder.sequence(*_base_codecs_body(builder)),
        exception_type=errors_type(builder),
    )
    statements, members = _dynamic_body(builder)
    const_function(
        builder,
        top,
        LABEL + ".dynamic",
        "dynamic",
        statements,
        builder.stage(builder.lower(builder.record(*[entry(member, builder.use(member)) for member in members]))),
    )
    top.append(builder.let("dynamic_given_type", bound_type(builder, ("record", DYNAMIC_SPEC))))
    set_function(
        builder,
        top,
        LABEL,
        "dynamic_given",
        builder.record(
            entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("argument", code_value_type(builder))
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("dynamic_given_type")),
        _dynamic_given_body(builder),
    )
    statements, staged = _queries_body(builder)
    const_function(builder, top, LABEL + ".queries", "queries", statements, staged)
    # versions and migration: host functions over the application's values (the migration's build result; its
    # coroutine as an option of a coroutine record, `callback_type`)
    migration_type = builder.field(builder.use("good_ormning_pg"), "migration_res", "type")
    set_function(
        builder,
        top,
        LABEL,
        "versions",
        migration_type,
        builder.module_builder.eval_type(),
        builder.sequence(*_versions_body(builder)),
        exception_type=errors_type(builder),
    )
    coroutine_type = coroutine_record_type(builder)
    top.append(
        builder.let("callback_type", builder.module_builder.call(builder.module_builder.types_option(), coroutine_type))
    )
    # `dynamic` as the host record a constant function's result is (`run`: a whole coroutine record, which the const_arg
    # spec reads a part of)
    dynamic_type = builder.record(
        *[
            entry(name, coroutine_record_constant_type(builder) if name == "run" else spec_type(builder, member_spec))
            for name, member_spec in DYNAMIC_SPEC
        ]
    )
    migration_argument_type = builder.record(
        entry("dynamic", dynamic_type),
        entry("migration", migration_type),
        entry("version", builder.module_builder.eval_type()),
        entry("callback", builder.use("callback_type")),
    )
    migration_result_type = builder.record(
        entry("migrate", coroutine_type), entry("get_schema_version", coroutine_type)
    )
    set_function(
        builder,
        top,
        LABEL,
        "migration",
        migration_argument_type,
        migration_result_type,
        builder.sequence(*_migration_body(builder)),
        exception_type=errors_type(builder),
    )
    top.append(builder.finish(builder.use("definer")))
    exported = [
        entry(name, builder.field(builder.use(name + "_definition"), "func")) for name in ["dynamic", "queries"]
    ]
    names = ["versions", "migration", "callback_type"]
    top.append(builder.return_(builder.record(*exported, *[entry(name, builder.use(name)) for name in names])))
    return top
