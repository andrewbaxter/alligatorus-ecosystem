"""good_ormning_pg_uv.atz: the runtime of good-ormning's postgres code (the crate's generated `migrate`,
`get_schema_version` and query functions: good-ormning-0.8.1 src/pg/mod.rs, good-ormning-core's
src/pg/query/generate.rs), as llvm coroutines over the async client postgres_uv.atz. An application builds its
schema versions, migration and queries with good_ormning_pg.atz one stage up (a lowered block yielding a record of the
`build_query` and `migrate` results: constants at the application's top level) and hands them to this module's
functions, which make the coroutines, awaited from the application's coroutines (`.call(...)`) on the executor
(executor_uv.atz).

Constant functions:
- `runtime(pg)`, `pg` the application's postgres_uv.atz client record (`client(setup(()))`): the runtime `rt` the other
  functions take: the error union below (made once, so every coroutine made over the same `rt` throws the same type:
  `rt.error`), the codecs (an encoder and a decoder per type below) and the client parts they use.
- `queries({rt, queries: {<name>: {query, order}, ...}})` -> `{<name>: coroutine, ...}`: `query` a built query
  (good_ormning_pg.atz's `build_query` result, `query_res`), `order` a constant tuple of parameter names (the crate's
  `arg_order` of `generate_query_functions`, which its query macros pass: the macro's parameter order). Per query the
  coroutine `gopu_<name>(c, p0, ...)`: `c` the connection (`pg.conn_mut`), then the query's parameters (`p<i>` is the
  statement's `$<i+1>`, the parameters in first-appearance order) by the types below, sorted by the position of their
  names in `order`, the unlisted ones first. It sends the statement through `pg.query_params` (the extended protocol:
  every parameter with its type oid, binary; every result column binary) and returns by the res count: none: nothing;
  maybe_one: an option of the first row (more rows are ignored, as the crate's `res.first()`); one: the row (any other
  row count is `rows`); many: a vec of the rows. A row with one output and no `res_name` is that output's value, else a
  record by output name. A query whose build failed is the function's compile error (the build's messages). Two
  `queries` calls in one application must not share a query name (the coroutines' names are `gopu_<name>`).
- `callback_t`: the option type over a coroutine record (`coro_fn`/`coro_dep` results, what executor_uv.atz's `task`
  takes): `migration`'s `callback`, `callback_t.some(co)` or `callback_t.none(())`.

Host functions (the application's top level, where its own coroutines are host values):
- `versions(migration_res)` -> type: the enumeration (enum_llvm.atz) of the migration's versions (good_ormning_pg.atz's
  `migrate` result), a variant without payload per version number, named `v<N>` (`v0`, `v1`, ...), in the migration's
  order: what a migration callback matches on. One enumeration per call: the application makes it once, before its
  callback coroutine (whose type names it), and gives it to `migration`. A migration whose build failed is the
  function's compile error (the build's messages).
- `migration({rt, migration: migration_res, version, callback: callback_t})` -> `{migrate, get_schema_version}`: two
  coroutines over `c` (`pg.conn_mut`); `version` the migration's enumeration (`versions(migration)`):
  - `migrate(c)`: the crate's algorithm: the init statements (creating `__good_version`), then a loop: `begin`; the
    lock statement (`update __good_version set lock = 1 where rid = 0 and lock = 0 returning version`); no row (another
    migration holds the lock): `rollback`, wait 100 ms (`ex.sleep` on the connection's stream's loop), again; a version
    past the latest is `version
    {latest, found}`; then each version newer than the database's: its statements, the version set (`$1` = its number,
    int8), then the callback, when one was given, awaited in place on `(version.v<N>, c)`: that version's variant and
    the same connection, inside the transaction; then the unlock statement and `commit`. A failure after `begin` (the
    lock statement's, the callback's included) sends `rollback`, then is rethrown (what tokio's `Transaction` drop
    does); a failing `rollback` is itself the error thrown.
  - `get_schema_version(c)` -> option(i64): the init statements, then the version: none for no row or -1.
  The callback is the application's own coroutine `(v: version, c: pg.conn_mut) -> void throws rt.error` (`coro_fn`
  over `fn_throws`; another declared type is `migration`'s compile error naming it), as a rule a `match` on `v`
  awaiting that version's queries (`queries` coroutines built against it) on `c`: the crate's migrate callback over its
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
| string | `pg.buf_ref` | owned `pg.buf` (the bytes) | 25 text | 25, 1043, 1042, 19, 705 | 1009 (+ 1015, 1014, 1003) |
| bytes | `pg.buf_ref` | owned `pg.buf` | 17 bytea | 17 | 1001 |
| utctime_s, utctime_ms, any_time | `timestamp` | `timestamp` | 1184 timestamptz | 1184 (in jiff's range) | 1185 |
| fixed_offset_time | `fixed` (sends the instant) | `fixed`, offset `{seconds: 0}` | 1184 | 1184 (as a time) | 1185 |
A custom type is its base prim. `opt` is option(T) (a NULL is none; the parameter of an owned base, text or bytes, is
the option's `ref`), `arr` a vec(T) (borrowed: the vec's `ref`), `arr` of `opt` a vec(option(T)) (NULL elements);
arrays are one-dimensional (an empty one has no dimensions). Values are postgres' binary formats (big endian;
timestamptz = microseconds since 2000-01-01 UTC). Times are jiff_llvm.atz's (the jiff port, kit_native.py; the x86_64
build, as this module is Linux's): `timestamp` is jiff's (`{second: i64, nanosecond: i32}`, the crate's jiff mode
`jiff::Timestamp`), `fixed` the record `{timestamp: jiff timestamp, offset: jiff offset}`; a timestamp is sent as
`timestamp_as_microsecond` minus 946684800000000 (2000-01-01 in microseconds since the epoch) and received through
`timestamp_from_microsecond` of the column's microseconds plus that offset, so postgres' microsecond precision is kept
both ways; a column outside jiff's timestamp range (-9999-01-01..9999-12-31) is `range`. `fixed`
(`rt.codecs.fixed.result`) stands for the crate's chrono `DateTime<FixedOffset>`, an instant with its offset (jiff has
no fixed-offset type: the record is this port's); a timestamptz carries no offset, so a result's is 0.
good_ormning_pg.atz's `types` has no fixed_offset_time, so no parameter or field has it; only a literal does, which
postgres types as text: its column is an `oid` error (as the crate's `DateTime<FixedOffset>` refuses a text column).

Errors: `rt.error`, a union thrown (an llvm exception) by every coroutine:
- `client {sql, error}`: the client's `error` (pg.error: io, protocol, auth, server) for the statement `sql` (an owned
  copy of its text);
- `version {latest, found}`: the database is at a version past the migration's latest;
- `null {sql, column}`: a NULL in a non-opt column (or a NULL element of a non-opt array);
- `length {sql, column}`: a fixed-size value of another byte length;
- `oid {sql, column, oid}`: a column (or an array's element type) of an oid the type doesn't accept;
- `range {sql, column}`: a u32 result outside 0..4294967295, or a timestamptz outside jiff's timestamp range;
- `array {sql, column}`: a malformed array (not one dimension, a truncated header or element);
- `rows {sql, count}`: a `one` query returned `count` rows.

Ownership: owned parameters are borrowed for the call (`buf_ref`, option and vec `ref`s); results are owned by the
caller; the coroutines hold nothing past a call.

Not ported: the crate's generated Rust types (custom types are their base values; there are no newtypes), the
`res_name` struct names (a record is structural), chrono (every time type is jiff's `timestamp`; `fixed` holds one
with an offset), and `tokio_postgres::GenericClient` (the connection is postgres_uv.atz's, a transaction is the
statements on it).
"""

from ..core import values
from ..source_builder import entry
from ..llvm.kit import Kit, eq_any
from ..llvm.kit import co_record_const_t, co_record_t
from ..target_builder import (
    TargetLlvm,
    argument,
    and_bool,
    body,
    const_argument,
    const_eval_in,
    convert,
    error_code_value,
    errors_type,
    fail_module,
    graft,
    is_equal,
    loc,
    module_fail,
    module_must,
    ok_code_value,
    opt_types_same,
    pointer_at,
    return_method,
    runtime_xx,
    set_function,
    spec_type,
    type_description,
    unwrap_code_value_method,
    lower_times,
    xx,
)
from ..uv import tasks
from . import pg

FILE = "good_ormning_pg_uv.atz"
LABEL = "good_ormning_pg_uv"
IMPORTS = ["lib", "vec", "option", "union", "enum", "jiff", "lt", "ex", "ex_str_of", "values", "gop"]
_TARGET = TargetLlvm()

# the members of the postgres_uv client the runtime takes (`pg_<name>` in its body)
POSTGRES_SPEC = [
    ("conn_mut", "type"),
    ("buf", "type"),
    ("buf_ref", "type"),
    ("buf_mut", "type"),
    ("oids_ref", "type"),
    ("columns_ref", "type"),
    ("result", "type"),
    ("error", "type"),
    ("t_Column", "type"),
    ("buf_new", "wrapper"),
    ("columns_new", "wrapper"),
    ("oids_new", "wrapper"),
    ("column_null", "wrapper"),
    ("column_value", "wrapper"),
    ("query_params", ("record", [("call", "wrapper")])),
]
# codec base -> (value type binding, owned (passed borrowed), parameter oid, array oid, result oids, array result oids)
BASES = {
    "i16": ("t_i16", False, 21, 1005, [21], [1005]),
    "i32": ("t_i32", False, 23, 1007, [23], [1007]),
    "i64": ("t_i64", False, 20, 1016, [20], [1016]),
    "u32": ("t_u32", False, 20, 1016, [20], [1016]),
    "f32": ("t_f32", False, 700, 1021, [700], [1021]),
    "f64": ("t_f64", False, 701, 1022, [701], [1022]),
    "bool": ("t_i1", False, 16, 1000, [16], [1000]),
    "text": ("pg_buf", True, 25, 1009, [25, 1043, 1042, 19, 705], [1009, 1015, 1014, 1003]),
    "bytes": ("pg_buf", True, 17, 1001, [17], [1001]),
    "time": ("t_time", False, 1184, 1185, [1184], [1185]),
    "fixed": ("t_fixed", False, 1184, 1185, [1184], [1185]),
}
# fixed-size bases: their byte count
SIZES = {"i16": 2, "i32": 4, "i64": 8, "u32": 8, "f32": 4, "f64": 8, "bool": 1, "time": 8, "fixed": 8}
SHAPES = ["", "opt_", "arr_", "arr_opt_"]
CODEC_NAMES = [shape + base for base in BASES for shape in SHAPES]
CODEC_SPEC = ("record", [("param", "type"), ("result", "type"), ("enc", "wrapper"), ("dec", "wrapper"), ("oid", "int")])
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
    "client": [("sql", "pg_buf"), ("error", "pg_error")],
    "version": [("latest", "t_i64"), ("found", "t_i64")],
    "null": [("sql", "pg_buf"), ("column", "t_usize")],
    "length": [("sql", "pg_buf"), ("column", "t_usize")],
    "oid": [("sql", "pg_buf"), ("column", "t_usize"), ("oid", "t_i32")],
    "range": [("sql", "pg_buf"), ("column", "t_usize")],
    "array": [("sql", "pg_buf"), ("column", "t_usize")],
    "rows": [("sql", "pg_buf"), ("count", "t_usize")],
}
# the runtime's fixed statements
STATIC_SQL = [("s_begin", "begin"), ("s_commit", "commit"), ("s_rollback", "rollback")]
DYNAMIC_SPEC = [
    *[("pg_" + name, member_spec) for name, member_spec in POSTGRES_SPEC],
    ("result_ref", "type"),
    ("error", "type"),
    *[("ek_" + kind, "wrapper") for kind in ERROR_KINDS],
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
    "t_time": "timestamp",
    "t_offset": "offset",
    "jf_as_us": "timestamp_as_microsecond",
    "jf_from_us": "timestamp_from_microsecond",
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
        """The coroutine `co` (the host local of its `call`) awaited in place."""
        builder = self.builder
        return builder.call(
            self.lower_use(coroutine), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def execute(self, text):
        """A statement without parameters (the owned byte vec binding `text`) run on `c`: its result."""
        builder = self.builder
        return builder.module_builder.labeled(
            "__x",
            builder.sequence(
                # the (empty) type and parameter vecs, bound: the call borrows them
                builder.let("__xo", self.call("pg_oids_new", builder.tuple())),
                builder.let("__xc", self.call("pg_columns_new", builder.tuple())),
                builder.module_builder.return_to(
                    "__x",
                    self.await_(
                        "run_call", builder.use("c"), builder.use(text), builder.use("__xo"), builder.use("__xc")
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
                self.lower_use("ek_" + kind), builder.record(*[entry(key, value) for key, value in fields.items()])
            ),
        )

    def throw_at(self, kind, **fields):
        """A decoding failure of the column `j` of the query `sql` (both bindings)."""
        builder = self.builder
        return self.throw(kind, sql=self.call("text_copy", builder.use("sql")), column=builder.use("j"), **fields)

    def owned_text(self, c_string):
        """A new owned byte vec of the text dependency host local `cs`."""
        builder = self.builder
        kit = self.kit
        return builder.module_builder.labeled(
            "__tb",
            builder.sequence(
                builder.let("__tb_b", self.call("pg_buf_new", builder.tuple())),
                builder.call(
                    builder.field(builder.use("__tb_b"), "extend"),
                    builder.module_builder.as_(
                        builder.tuple(kit.c_string(c_string), kit.c_string_length(c_string)),
                        self.lower_use("ex_str_of"),
                    ),
                ),
                builder.module_builder.return_to(
                    "__tb", builder.call_method_no_argument(builder.use("__tb_b"), "move")
                ),
            ),
        )

    def run_text(self, c_string, binding):
        """Statements (a list): the text dependency host local `cs` run on `c`, its result bound as `bind`."""
        builder = self.builder
        return [
            builder.let(binding + "_t", self.owned_text(c_string)),
            builder.let(binding, self.execute(binding + "_t")),
        ]

    def big_endian_get(self, buffer, at, count):
        """The `n` bytes of the byte vec `b` from `at` as a big endian u64."""
        return self.call("be_get", buffer, at, count)

    def big_endian_put(self, buffer, value, count):
        """Statement: the low `n` bytes of the u64 `x` pushed onto `b`, big endian."""
        return self.call("be_put", buffer, value, self.usize(count))

    def equals_any(self, value, values_):
        kit = self.kit
        return eq_any(self.builder, value, [kit.number(accepted, "type_i32") for accepted in values_], kit.or_)

    def decode_i64(self, result, sql):
        """Column 0 of row 0 of the result binding `r` (the statement `sql`) as an i64."""
        builder = self.builder
        decoder = builder.lower(
            builder.field(builder.call_method(builder.use("codecs"), "get", builder.string("i64")), "dec")
        )
        return builder.call(decoder, builder.tuple(builder.use(result), self.usize(0), self.usize(0), builder.use(sql)))


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("lib"), "fn_throws"),
        builder.record(
            entry("parameters", builder.tuple(*[builder.use(type_binding) for type_binding in parameters])),
            entry("ret", builder.use(return_type)),
            entry("throws", builder.use("error")),
        ),
    )


def _dependency(builder, statements, name, parameters, return_type, body_, coroutine=False):
    """A dependency of the runtime (a function, labeled `fn`; or a coroutine): `params` (name, type binding) pairs."""
    statements.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use("lib"), "coro_dep" if coroutine else "func_dep"),
                builder.record(
                    entry("name", builder.string("gopu_" + name)),
                    entry(
                        "parameters",
                        builder.tuple(
                            *[builder.string(parameter_name) for parameter_name, _type_binding in parameters]
                        ),
                    ),
                    entry(
                        "ty",
                        _function_type(
                            builder, [type_binding for _type_binding, type_binding in parameters], return_type
                        ),
                    ),
                    entry("body", builder.stage(body_ if coroutine else builder.module_builder.labeled("fn", body_))),
                ),
            ),
        )
    )


def _scratch(generator, unsigned):
    """Statements binding `__sm`, a zeroed stack block a float's bits go through, and `__sp`, its address as a pointer
    to the unsigned integer `uint`; and the pointer as one to a type named by its suffix (`f32`, `f64`)."""
    builder = generator.builder
    statements = [
        builder.let(
            "__sm",
            builder.call(builder.lower(builder.field(builder.use("values"), "zero")), generator.lower_use("t_scratch")),
        ),
        builder.let(
            "__sp",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "address_of")),
                builder.record(entry("value", builder.use("__sm")), entry("to", generator.lower_use("t_p" + unsigned))),
            ),
        ),
    ]
    return statements, lambda type_suffix: convert(
        builder, generator.lower_use("pointer_cast"), builder.use("__sp"), generator.lower_use("t_p" + type_suffix)
    )


def _put_body(generator, base):
    """The body of `put_<base>(o, x)`: the binary form of `x` pushed onto the byte vec `o`."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    if base in ("text", "bytes"):
        return builder.call(
            builder.field(use("o"), "extend"), builder.call(builder.field(use("x"), "slice"), builder.tuple())
        )
    if base == "bool":
        return builder.call(
            builder.field(use("o"), "push"),
            builder.if_else(use("x"), kit.number(1, "type_u8"), kit.number(0, "type_u8")),
        )
    if base == "time":
        microseconds = kit.subtract(
            generator.call("jf_as_us", use("x")), kit.number(POSTGRES_EPOCH_MICROSECONDS, "type_i64")
        )
        return generator.big_endian_put(use("o"), kit.wrap(microseconds, "type_u64"), 8)
    if base == "fixed":
        return generator.call("put_time", use("o"), builder.field(use("x"), "timestamp"))
    if base in ("f32", "f64"):
        unsigned = "u32" if base == "f32" else "u64"
        scratch_statements, pointer_as = _scratch(generator, unsigned)
        return builder.sequence(
            *scratch_statements,
            builder.module_builder.set(pointer_at(builder, pointer_as(base), builder.number(0)), use("x")),
            builder.let("__bits", pointer_at(builder, use("__sp"), builder.number(0))),
            generator.big_endian_put(
                use("o"),
                kit.wrap(builder.module_builder.as_(use("__bits"), generator.lower_use("t_" + unsigned)), "type_u64"),
                SIZES[base],
            ),
        )
    return generator.big_endian_put(use("o"), kit.wrap(use("x"), "type_u64"), SIZES[base])


def _get_body(generator, base):
    """The body of `get_<base>(b, at, n, sql, j)`: the value of the `n` bytes of `b` from `at` (column `j`)."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    statements = []
    if base in SIZES:
        statements.append(kit.if_(kit.not_equal(use("n"), generator.usize(SIZES[base])), generator.throw_at("length")))
    raw = generator.big_endian_get(use("b"), use("at"), use("n"))

    def i64(value):
        return kit.number(value, "type_i64")

    if base in ("text", "bytes"):
        sub_slice = builder.call(
            builder.field(builder.call(builder.field(use("b"), "slice"), builder.tuple()), "sub"),
            builder.tuple(use("at"), kit.add(use("at"), use("n"))),
        )
        statements += [
            builder.let("o", generator.call("pg_buf_new", builder.tuple())),
            builder.call(builder.field(use("o"), "extend"), sub_slice),
            kit.return_(builder.call_method_no_argument(use("o"), "move")),
        ]
    elif base == "bool":
        statements.append(
            kit.return_(kit.not_equal(builder.call(builder.field(use("b"), "at"), use("at")), kit.number(0, "type_u8")))
        )
    elif base == "u32":
        statements += [
            builder.let("w", kit.wrap(raw, "type_i64")),
            kit.if_(
                kit.or_(kit.less(use("w"), i64(0)), kit.greater(use("w"), i64(4294967295))), generator.throw_at("range")
            ),
            kit.return_(kit.wrap(use("w"), "type_u32")),
        ]
    elif base == "time":
        decoded = generator.call("jf_from_us", kit.add(kit.wrap(raw, "type_i64"), i64(POSTGRES_EPOCH_MICROSECONDS)))
        statements.append(
            builder.match_of(
                decoded, "__t", None, ("ok", kit.return_(use("__t"))), ("err", generator.throw_at("range"))
            )
        )
    elif base == "fixed":
        timestamp = generator.call("get_time", use("b"), use("at"), use("n"), use("sql"), use("j"))
        offset = builder.module_builder.as_(
            builder.record(entry("seconds", kit.number(0, "type_i32"))), generator.lower_use("t_offset")
        )
        statements.append(
            kit.return_(
                builder.module_builder.as_(
                    builder.record(entry("timestamp", timestamp), entry("offset", offset)),
                    generator.lower_use("t_fixed"),
                )
            )
        )
    elif base in ("f32", "f64"):
        unsigned = "u32" if base == "f32" else "u64"
        scratch_statements, pointer_as = _scratch(generator, unsigned)
        statements += [
            *scratch_statements,
            builder.module_builder.set(
                pointer_at(builder, use("__sp"), builder.number(0)), kit.wrap(raw, "t_" + unsigned)
            ),
            builder.let("__f", pointer_at(builder, pointer_as(base), builder.number(0))),
            kit.return_(builder.module_builder.as_(use("__f"), generator.lower_use("t_" + base))),
        ]
    else:
        statements.append(kit.return_(kit.wrap(raw, BASES[base][0])))
    return builder.sequence(*statements)


def _element_put(generator, base, buffer, element):
    """Statements: the array element `x` (its length, then its bytes) pushed onto `b`."""
    builder = generator.builder
    return [
        builder.let("__element_type", generator.call("pg_buf_new", builder.tuple())),
        generator.call("put_" + base, builder.use("__element_type"), element),
        generator.big_endian_put(
            buffer, generator.kit.wrap(builder.field(builder.use("__element_type"), "len"), "type_u64"), 4
        ),
        builder.call(
            builder.field(buffer, "extend"),
            builder.call(builder.field(builder.use("__element_type"), "slice"), builder.tuple()),
        ),
    ]


def _encode_body(generator, shape, base):
    """The body of `enc_<shape><base>(x)`: the parameter `x` as a `Column`."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    buffer = use("b")
    new_buffer = builder.let("b", generator.call("pg_buf_new", builder.tuple()))
    done = kit.return_(generator.call("pg_column_value", builder.call_method_no_argument(buffer, "move")))
    if shape == "":
        return builder.sequence(new_buffer, generator.call("put_" + base, buffer, use("x")), done)
    if shape == "opt_":
        return builder.match_of(
            use("x"),
            "xv",
            None,
            ("none", kit.return_(generator.call("pg_column_null", builder.tuple()))),
            ("some", builder.sequence(new_buffer, generator.call("put_" + base, buffer, use("xv")), done)),
        )
    element = builder.call(builder.field(use("x"), "at"), use("i"))
    if shape == "arr_":
        put_element = builder.sequence(*_element_put(generator, base, buffer, element))
    else:
        put_element = builder.match_of(
            element,
            "ev",
            None,
            ("none", generator.big_endian_put(buffer, kit.number(4294967295, "type_u64"), 4)),
            ("some", builder.sequence(*_element_put(generator, base, buffer, use("ev")))),
        )

    def u64(value):
        return kit.number(value, "type_u64")

    element_oid = u64(BASES[base][2])
    return builder.sequence(
        new_buffer,
        builder.let("n", builder.field(use("x"), "len")),
        # an empty array: no dimensions
        kit.if_(
            kit.equal(use("n"), generator.usize(0)),
            generator.big_endian_put(buffer, u64(0), 4),
            generator.big_endian_put(buffer, u64(0), 4),
            generator.big_endian_put(buffer, element_oid, 4),
            done,
        ),
        # one dimension (the has-null flag 0: the server derives it), its size and lower bound 1, the elements
        *[
            generator.big_endian_put(buffer, value, 4)
            for value in [u64(1), u64(0), element_oid, kit.wrap(use("n"), "type_u64"), u64(1)]
        ],
        builder.let("i", generator.usize(0)),
        kit.loop(
            "l",
            kit.if_(kit.equal(use("i"), use("n")), kit.break_("l")),
            put_element,
            kit.set(use("i"), kit.add(use("i"), generator.usize(1))),
        ),
        done,
    )


def _decode_array(generator, shape, base, get):
    """The decoding of an array column (`cv`, its bytes) into a vec."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use
    byte_length = use("bl")

    def i32(value):
        return kit.number(value, "type_i32")

    def i32_at(at):
        return kit.wrap(generator.big_endian_get(use("cv"), at, generator.usize(4)), "type_i32")

    if shape == "arr_opt_":

        def some(value):
            return generator.call("o_" + base + "_some", value)

        element_null = builder.call(
            builder.field(use("out"), "push"), generator.call("o_" + base + "_none", builder.tuple())
        )
    else:

        def some(value):
            return value

        element_null = generator.throw_at("null")
    return builder.sequence(
        builder.let("bl", builder.field(use("cv"), "len")),
        kit.if_(kit.less(byte_length, generator.usize(12)), generator.throw_at("array")),
        builder.let("nd", i32_at(generator.usize(0))),
        builder.let("eo", i32_at(generator.usize(8))),
        builder.let("out", generator.call(("vo_" if shape == "arr_opt_" else "v_") + base + "_new", builder.tuple())),
        kit.if_(kit.equal(use("nd"), i32(0)), kit.return_(builder.call_method_no_argument(use("out"), "move"))),
        kit.if_(
            kit.or_(kit.not_equal(use("nd"), i32(1)), kit.less(byte_length, generator.usize(20))),
            generator.throw_at("array"),
        ),
        kit.if_(
            builder.not_(generator.equals_any(use("eo"), BASES[base][4])), generator.throw_at("oid", oid=use("eo"))
        ),
        builder.let("cnt", i32_at(generator.usize(12))),
        kit.if_(kit.less(use("cnt"), i32(0)), generator.throw_at("array")),
        builder.let("n", kit.wrap(use("cnt"), "type_usize")),
        builder.let("pos", generator.usize(20)),
        builder.let("ei", generator.usize(0)),
        kit.loop(
            "l",
            kit.if_(kit.equal(use("ei"), use("n")), kit.break_("l")),
            kit.if_(kit.greater(kit.add(use("pos"), generator.usize(4)), byte_length), generator.throw_at("array")),
            builder.let("el", i32_at(use("pos"))),
            kit.set(use("pos"), kit.add(use("pos"), generator.usize(4))),
            kit.if_else(
                kit.equal(use("el"), i32(-1)),
                element_null,
                builder.sequence(
                    kit.if_(kit.less(use("el"), i32(0)), generator.throw_at("array")),
                    builder.let("ln", kit.wrap(use("el"), "type_usize")),
                    kit.if_(kit.greater(kit.add(use("pos"), use("ln")), byte_length), generator.throw_at("array")),
                    builder.call(builder.field(use("out"), "push"), some(get(use("pos"), use("ln")))),
                    kit.set(use("pos"), kit.add(use("pos"), use("ln"))),
                ),
            ),
            kit.set(use("ei"), kit.add(use("ei"), generator.usize(1))),
        ),
        kit.return_(builder.call_method_no_argument(use("out"), "move")),
    )


def _decode_body(generator, shape, base):
    """The body of `dec_<shape><base>(r, i, j, sql)`: column `j` of row `i` of the result `r` (of the query `sql`)."""
    builder = generator.builder
    kit = generator.kit
    use = builder.use

    def get(at, value):
        return generator.call("get_" + base, use("cv"), at, value, use("sql"), use("j"))

    accepted_oids = BASES[base][5] if shape.startswith("arr") else BASES[base][4]
    column = builder.call(
        builder.field(
            builder.field(builder.call(builder.field(builder.field(use("r"), "rows"), "at"), use("i")), "columns"), "at"
        ),
        use("j"),
    )
    null = (
        kit.return_(generator.call("o_" + base + "_none", builder.tuple()))
        if shape == "opt_"
        else generator.throw_at("null")
    )
    whole = get(generator.usize(0), builder.field(use("cv"), "len"))
    value = {
        "": lambda: kit.return_(whole),
        "opt_": lambda: kit.return_(generator.call("o_" + base + "_some", whole)),
        "arr_": lambda: _decode_array(generator, shape, base, get),
        "arr_opt_": lambda: _decode_array(generator, shape, base, get),
    }[shape]()
    return builder.sequence(
        builder.let(
            "ft",
            builder.field(builder.call(builder.field(builder.field(use("r"), "fields"), "at"), use("j")), "type_oid"),
        ),
        kit.if_(builder.not_(generator.equals_any(use("ft"), accepted_oids)), generator.throw_at("oid", oid=use("ft"))),
        builder.match_of(column, "cv", None, ("null", null), ("value", value)),
    )


def _library_type(builder, binding, factory, factory_argument):
    return builder.let(binding, builder.call(builder.field(builder.use("lib"), factory), factory_argument))


def _dynamic_body(builder):
    """`runtime(pg)`: the host statements and the names of the record it yields."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    statements = [builder.let(name, builder.lower(builder.use(name))) for name in IMPORTS]
    statements += const_argument(
        builder, LABEL + ".runtime", argument(builder, "argument"), ("record", POSTGRES_SPEC), "pg", "pg"
    )
    for name, _ in POSTGRES_SPEC:
        statements.append(builder.let("pg_" + name, builder.field(use("pg"), name)))
    statements.append(builder.let("pg_query_params_call", builder.field(use("pg_query_params"), "call")))
    for name in PRIMITIVES:
        statements.append(builder.let("t_" + name, builder.field(use("lib"), name)))
    for name in ["u32", "u64", "f32", "f64"]:
        statements.append(_library_type(builder, "t_p" + name, "ptr", use("t_" + name)))
    statements.append(builder.let("pointer_cast", builder.field(use("lib"), "pointer_cast")))
    scratch_field = builder.call(
        builder.field(use("lib"), "field"),
        builder.record(entry("key", builder.string("w")), entry("ty", use("type_i64"))),
    )
    statements.append(
        _library_type(
            builder,
            "t_scratch",
            "struct",
            builder.record(
                entry("name", builder.string("gopu.scratch")), entry("fields", builder.tuple(scratch_field))
            ),
        )
    )
    for jiff_binding, export in JIFF_PARTS.items():
        statements.append(builder.let(jiff_binding, builder.field(use("jiff"), export)))
    statements.append(
        _library_type(
            builder,
            "t_fixed",
            "record",
            builder.record(entry("timestamp", use("t_time")), entry("offset", use("t_offset"))),
        )
    )
    statements.append(
        builder.let(
            "result_ref",
            builder.call(
                builder.field(use("lt"), "ref"),
                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", use("pg_result"))),
            ),
        )
    )
    # the error
    statements.append(
        builder.let(
            "ek_d",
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
                "ekp_" + kind,
                "record",
                builder.record(*[entry(name, use(type_binding)) for name, type_binding in fields]),
            )
        )
        payloads.append(entry(kind, use("ekp_" + kind)))
    union_implementation = builder.record(
        entry("union", builder.field(use("ek_d"), "raw")), entry("payloads", builder.record(*payloads))
    )
    statements.append(builder.let("ek_i", builder.call(builder.field(use("union"), "impl"), union_implementation)))
    statements.append(builder.let("error", builder.field(use("ek_i"), "type")))
    for kind in ERROR_KINDS:
        statements.append(
            builder.let(
                "ek_" + kind,
                builder.call(builder.field(builder.field(use("ek_i"), "make"), "get"), builder.string(kind)),
            )
        )
    for sql_binding, text in STATIC_SQL:
        statements.append(_c_string(builder, sql_binding, builder.string("gopu_" + sql_binding), builder.string(text)))
    # the types of each base: its value, parameter, option and vecs
    for base, (value_type, owned, *_rest) in BASES.items():
        statements.append(builder.let("tv_" + base, use(value_type)))
        statements.append(builder.let("tp_" + base, use("pg_buf_ref") if owned else use(value_type)))
        statements.append(builder.let("o_" + base, builder.call(builder.field(use("option"), "type"), use(value_type))))
        statements.append(builder.let("v_" + base, builder.call(builder.field(use("vec"), "type"), use(value_type))))
        statements.append(
            builder.let(
                "vo_" + base, builder.call(builder.field(use("vec"), "type"), builder.field(use("o_" + base), "type"))
            )
        )
        for part in ["type", "ref", "some", "none"]:
            statements.append(builder.let(f"o_{base}_{part}", builder.field(use("o_" + base), part)))
        for vec_prefix in ["v_", "vo_"]:
            for part in ["type", "ref", "new"]:
                statements.append(
                    builder.let(f"{vec_prefix}{base}_{part}", builder.field(use(vec_prefix + base), part))
                )
    statements.append(builder.let("i64_some", use("o_i64_some")))
    statements.append(builder.let("i64_none", use("o_i64_none")))
    copied = builder.call(
        builder.field(use("o"), "extend"), builder.call(builder.field(use("s"), "slice"), builder.tuple())
    )
    new_output = builder.let("o", generator.call("pg_buf_new", builder.tuple()))
    _dependency(
        builder,
        statements,
        "text_copy",
        [("s", "pg_buf_ref")],
        "pg_buf",
        builder.sequence(new_output, copied, kit.return_(builder.call_method_no_argument(use("o"), "move"))),
    )
    step = kit.set(use("i"), kit.add(use("i"), generator.usize(1)))
    byte = kit.wrap(builder.call(builder.field(use("b"), "at"), kit.add(use("at"), use("i"))), "type_u64")
    _dependency(
        builder,
        statements,
        "be_get",
        [("b", "pg_buf_ref"), ("at", "t_usize"), ("n", "t_usize")],
        "type_u64",
        builder.sequence(
            builder.let("r", kit.number(0, "type_u64")),
            builder.let("i", generator.usize(0)),
            kit.loop(
                "l",
                kit.if_(kit.equal(use("i"), use("n")), kit.break_("l")),
                kit.set(use("r"), kit.or_(kit.shift_left(use("r"), kit.number(8, "type_u64")), byte)),
                step,
            ),
            kit.return_(use("r")),
        ),
    )
    _dependency(
        builder,
        statements,
        "be_put",
        [("b", "pg_buf_mut"), ("x", "t_u64"), ("n", "t_usize")],
        "type_void",
        builder.sequence(
            builder.let("i", generator.usize(0)),
            kit.loop(
                "l",
                kit.if_(kit.equal(use("i"), use("n")), kit.break_("l")),
                builder.let(
                    "sh",
                    kit.wrap(
                        kit.multiply(
                            kit.subtract(kit.subtract(use("n"), use("i")), generator.usize(1)), generator.usize(8)
                        ),
                        "type_u64",
                    ),
                ),
                builder.call(
                    builder.field(use("b"), "push"), kit.wrap(kit.shift_right_unsigned(use("x"), use("sh")), "type_u8")
                ),
                step,
            ),
        ),
    )
    # run((c, sql, oids, cols)): one statement through the extended protocol, a client failure thrown as `client`
    caught = generator.throw(
        "client",
        sql=generator.call("text_copy", use("sql")),
        error=builder.call_method_no_argument(use("__pe"), "move"),
    )
    _dependency(
        builder,
        statements,
        "run",
        [("c", "pg_conn_mut"), ("sql", "pg_buf_ref"), ("oids", "pg_oids_ref"), ("cols", "pg_columns_ref")],
        "pg_result",
        builder.sequence(
            builder.module_builder.try_catch_finally(
                builder.return_(
                    generator.await_("pg_query_params_call", use("c"), use("sql"), use("oids"), use("cols"))
                ),
                ("__pe", generator.lower_use("pg_error"), caught),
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
            [("o", "pg_buf_mut"), ("x", "tp_" + base)],
            "type_void",
            _put_body(generator, base),
        )
        get_parameters = [
            ("b", "pg_buf_ref"),
            ("at", "t_usize"),
            ("n", "t_usize"),
            ("sql", "pg_buf_ref"),
            ("j", "t_usize"),
        ]
        _dependency(builder, statements, "get_" + base, get_parameters, "tv_" + base, _get_body(generator, base))
        owned = BASES[base][1]
        for shape in SHAPES:
            codec_name = shape + base
            parameter, result = {
                "": ("tp_" + base, "tv_" + base),
                "opt_": (f"o_{base}_ref" if owned else f"o_{base}_type", f"o_{base}_type"),
                "arr_": (f"v_{base}_ref", f"v_{base}_type"),
                "arr_opt_": (f"vo_{base}_ref", f"vo_{base}_type"),
            }[shape]
            _dependency(
                builder,
                statements,
                "enc_" + codec_name,
                [("x", parameter)],
                "pg_t_Column",
                _encode_body(generator, shape, base),
            )
            decode_parameters = [("r", "result_ref"), ("i", "t_usize"), ("j", "t_usize"), ("sql", "pg_buf_ref")]
            _dependency(
                builder,
                statements,
                "dec_" + codec_name,
                decode_parameters,
                result,
                _decode_body(generator, shape, base),
            )
            oid = BASES[base][3] if shape.startswith("arr") else BASES[base][2]
            fields = [
                ("param", use(parameter)),
                ("result", use(result)),
                ("enc", use("enc_" + codec_name)),
                ("dec", use("dec_" + codec_name)),
            ]
            codecs.append(entry(codec_name, builder.record(*fields, entry("oid", builder.int_of(oid)))))
    statements.append(builder.let("codecs", builder.record(*codecs)))
    return statements, [name for name, _ in DYNAMIC_SPEC]


def _lets(builder):
    """The start of a function body making coroutines: the imports lowered in, the primitive types (`t_<name>`)."""
    statements = [builder.let(name, builder.lower(builder.use(name))) for name in IMPORTS]
    for name in PRIMITIVES:
        statements.append(builder.let("t_" + name, builder.field(builder.use("lib"), name)))
    # tasks.Io's awaits name the target `llvm`
    statements.append(builder.let("llvm", builder.use("lib")))
    return statements


def _dynamic_members(builder):
    """The runtime `k_rt`'s members bound by name (`codecs`: the host map of codecs by name)."""
    use = builder.use
    statements = [builder.let(name, builder.field(use("k_rt"), name)) for name, _ in DYNAMIC_SPEC]
    statements.append(builder.let("run_call", builder.field(use("run"), "call")))
    return statements


def _push_stage(builder, list_name, expr):
    return builder.push(builder.use(list_name), builder.stage(expr))


def _key_of(builder, text):
    return builder.module_builder.as_(text, builder.module_builder.types_constkey())


def _c_string(builder, binding, name, text):
    """Host statement: the text dependency `bind` (`name`, `text` host strings)."""
    return builder.let(
        binding,
        builder.call(
            builder.field(builder.use("lib"), "c_string_dependency"),
            builder.record(entry("name", name), entry("text", text)),
        ),
    )


def _host_function_type(builder, parameters, return_type):
    """Host expression: the throwing function type over the host list of parameter types `params`."""
    use = builder.use
    return builder.call(
        builder.field(use("lib"), "h_fn_throws"),
        builder.record(entry("parameters", parameters), entry("ret", return_type), entry("throws", use("error"))),
    )


def _sequence_expression(builder, statements):
    """Host expression: the staged sequence of the host list of staged statements `stmts` (at `loc(e)`)."""
    return builder.call(
        builder.eval_builtin("expr_seq"),
        builder.record(
            entry("loc", loc(builder)),
            entry("exprs", builder.use(statements)),
            entry("return_stop", builder.boolean(True)),
        ),
    )


def _host_dependency(builder, binding, factory, name, parameters, type_, body_):
    """Host statement: the dependency `bind` made by the llvm module's `factory` (host values throughout)."""
    fields = builder.record(
        entry("name", name), entry("parameters", parameters), entry("ty", type_), entry("body", body_)
    )
    return builder.let(binding, builder.call(builder.field(builder.use("lib"), factory), fields))


def _strings(builder, *items):
    return builder.list_new(builder.module_builder.types_string(), *items)


def _types(builder, *items):
    return builder.list_new(builder.module_builder.eval_type(), *items)


def _fail(builder, label, message):
    """Host statement: the const function's error result `<label>: <msg>`."""
    return return_method(
        builder, error_code_value(builder, loc(builder), builder.concatenate(builder.string(label + ": "), message))
    )


def _codec_key(builder, type_):
    """Host expression: the codec name of the good-ormning type `ty` (a `type` record `{arr, opt, type: {custom,
    type: type_prim}}`): `<shape><base>`, the base by the prim variant, the shape by the `arr`/`opt` flags."""
    base = builder.match_of(
        builder.field(type_, "type", "type"),
        "__pp",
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
    """Host statements binding `as` to the names `p<i>` of the built query `r`'s parameters in the order of the
    coroutine's arguments: sorted by the position of their names in `order` (a host list of names), the unlisted ones
    first (the crate's `arg_order`)."""
    use = builder.use

    def parameter_name(index):
        return builder.concatenate(builder.string("p"), builder.to_string(index))

    listed_count = builder.foreach(
        order,
        "on",
        builder.if_only(
            builder.equal(use("on"), builder.field(use("pa"), "name")), builder.increment(builder.field(use("ls"), "v"))
        ),
    )
    return [
        builder.let("as", _strings(builder)),
        builder.let("ai", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.field(use("r"), "args"),
            "pa",
            builder.sequence(
                builder.let("ls", builder.record(entry("v", builder.int_of(0)))),
                listed_count,
                builder.if_only(
                    builder.equal(builder.field(use("ls"), "v"), builder.int_of(0)),
                    builder.push(use("as"), parameter_name(builder.field(use("ai"), "v"))),
                ),
                builder.increment(builder.field(use("ai"), "v")),
            ),
        ),
        builder.foreach(
            order,
            "on",
            builder.sequence(
                builder.let("aj", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    builder.field(use("r"), "args"),
                    "pa",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(use("on"), builder.field(use("pa"), "name")),
                            builder.push(use("as"), parameter_name(builder.field(use("aj"), "v"))),
                        ),
                        builder.increment(builder.field(use("aj"), "v")),
                    ),
                ),
            ),
        ),
    ]


def _queries_body(builder):
    """`queries({rt, queries})`: the host statements and the staged record of the coroutines."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    label = LABEL + ".queries"
    expression_type = builder.module_builder.types_expr()
    entry_type = builder.module_builder.builtin("types", "expr_record_entry")
    query_type = builder.lower(builder.field(use("gop"), "query_res", "type"))
    query_spec = (
        "record",
        [("query", ("object", query_type)), ("order", ("tuple", "string", builder.module_builder.types_string()))],
    )
    statements = _lets(builder)
    spec = ("record", [("rt", ("record", DYNAMIC_SPEC)), ("queries", ("map", query_spec))])
    statements += const_argument(builder, label, argument(builder, "argument"), spec, "k", "argument")
    statements += _dynamic_members(builder)

    def stage_push(expr):
        return _push_stage(builder, "stmts", expr)

    def codec(codec_key):
        return builder.call_method(use("codecs"), "get", codec_key)

    def expression_entry(key, value):
        return builder.call(
            builder.eval_builtin("expr_record_entry"), builder.record(entry("key", key), entry("value", value))
        )

    def finish(return_type):
        """The query's coroutine `gopu_<name>` (params, the staged statements, result `ret_t`) as its entry."""
        return builder.sequence(
            _host_dependency(
                builder,
                "co",
                "coroutine_dependency",
                builder.concatenate(builder.string("gopu_"), use("qname")),
                use("parameter_names"),
                _host_function_type(builder, use("ptypes"), return_type),
                _sequence_expression(builder, "stmts"),
            ),
            builder.push(
                use("entries"),
                expression_entry(builder.stage(builder.lower(use("qname"))), builder.stage(builder.lower(use("co")))),
            ),
        )

    sql = use("__sql")
    rows_length = builder.field(builder.field(use("__r"), "rows"), "len")

    def row_at(index):
        return generator.call("row_make", use("__r"), index, sql)

    column_index = kit.number(builder.lower(builder.field(use("oi"), "v")), "type_usize")
    decode_call = builder.call(
        builder.lower(builder.field(use("od"), "dec")), builder.tuple(use("r"), use("i"), column_index, use("sql"))
    )
    parameter_use = builder.module_builder.scope_use_key(builder.lower(_key_of(builder, use("pn"))))

    # the row: one output and no `res_name` is the value itself, else a record by output name
    def record():
        return builder.if_else(
            builder.field(builder.field(use("r"), "res_name"), "is_some"),
            builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
            builder.not_(builder.equal(builder.field(builder.field(use("r"), "returns"), "len"), builder.int_of(1))),
        )

    first_output = builder.call_method(builder.field(use("r"), "returns"), "get", builder.int_of(0))

    def row_lets():
        """Host statements binding `row_t` and `row_make(r, i, sql)` (the row of the result `r`), for a res count
        with rows."""
        return [
            builder.let("rt_", record()),
            builder.let(
                "row_t",
                builder.if_else(
                    use("rt_"),
                    builder.call(builder.field(use("lib"), "h_record"), use("rm")),
                    builder.field(codec(_codec_key(builder, builder.field(first_output, "type"))), "result"),
                ),
            ),
            builder.let(
                "row_body",
                builder.if_else(
                    use("rt_"),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", use("rents"))),
                    ),
                    builder.field(builder.call_method(use("rents"), "get", builder.int_of(0)), "value"),
                ),
            ),
            _host_dependency(
                builder,
                "row_make",
                "function_dependency",
                builder.concatenate(builder.string("gopu_row_"), use("qname")),
                _strings(builder, builder.string("r"), builder.string("i"), builder.string("sql")),
                _host_function_type(
                    builder, _types(builder, use("result_ref"), use("type_usize"), use("pg_buf_ref")), use("row_t")
                ),
                use("row_body"),
            ),
        ]

    one = builder.sequence(
        *row_lets(),
        stage_push(
            kit.if_(
                kit.not_equal(rows_length, generator.usize(1)),
                generator.throw("rows", sql=generator.call("text_copy", sql), count=rows_length),
            )
        ),
        stage_push(builder.return_(row_at(generator.usize(0)))),
        finish(use("row_t")),
    )
    maybe_one = builder.sequence(
        *row_lets(),
        builder.let("ro", builder.call(builder.field(use("option"), "type"), use("row_t"))),
        stage_push(
            builder.return_(
                builder.if_else(
                    kit.equal(rows_length, generator.usize(0)),
                    builder.call(builder.lower(builder.field(use("ro"), "none")), builder.tuple()),
                    builder.call(builder.lower(builder.field(use("ro"), "some")), row_at(generator.usize(0))),
                )
            )
        ),
        finish(builder.field(use("ro"), "type")),
    )
    many = builder.sequence(
        *row_lets(),
        builder.let("rv", builder.call(builder.field(use("vec"), "type"), use("row_t"))),
        stage_push(builder.let("__o", builder.call(builder.lower(builder.field(use("rv"), "new")), builder.tuple()))),
        stage_push(builder.let("__i", generator.usize(0))),
        stage_push(
            kit.loop(
                "rl",
                kit.if_(kit.equal(use("__i"), rows_length), kit.break_("rl")),
                builder.call(builder.field(use("__o"), "push"), row_at(use("__i"))),
                kit.set(use("__i"), kit.add(use("__i"), generator.usize(1))),
            )
        ),
        stage_push(builder.return_(builder.call_method_no_argument(use("__o"), "move"))),
        finish(builder.field(use("rv"), "type")),
    )
    ok_statements = [
        _c_string(
            builder, "cs", builder.concatenate(builder.string("gopu_q_"), use("qname")), builder.field(use("r"), "sql")
        ),
        builder.let("ptypes", _types(builder, use("pg_conn_mut"))),
        builder.let("parameter_names", _strings(builder, builder.string("c"))),
        builder.let("stmts", builder.list_new(expression_type)),
        builder.let("pi", builder.record(entry("v", builder.int_of(0)))),
        stage_push(builder.let("__sql", generator.owned_text("cs"))),
        stage_push(builder.let("__oids", generator.call("pg_oids_new", builder.tuple()))),
        stage_push(builder.let("__cols", generator.call("pg_columns_new", builder.tuple()))),
        # the statement's parameters `p0`.. ($1..): each its type oid and its binary value; the coroutine's
        # parameters are in the function's argument order (`as`)
        builder.let("pts", builder.map_new(builder.module_builder.types_string(), builder.module_builder.eval_type())),
        builder.foreach(
            builder.field(use("r"), "args"),
            "pa",
            builder.sequence(
                builder.let("cd", codec(_codec_key(builder, builder.field(use("pa"), "type")))),
                builder.let(
                    "pn", builder.concatenate(builder.string("p"), builder.to_string(builder.field(use("pi"), "v")))
                ),
                builder.increment(builder.field(use("pi"), "v")),
                builder.call_method(use("pts"), "put", builder.tuple(use("pn"), builder.field(use("cd"), "param"))),
                stage_push(
                    builder.call(
                        builder.field(use("__oids"), "push"),
                        builder.module_builder.as_(
                            builder.lower(builder.field(use("cd"), "oid")), generator.lower_use("type_i32")
                        ),
                    )
                ),
                stage_push(
                    builder.call(
                        builder.field(use("__cols"), "push"),
                        builder.call(builder.lower(builder.field(use("cd"), "enc")), parameter_use),
                    )
                ),
            ),
        ),
        *_query_arguments(builder, builder.field(use("qin"), "order")),
        builder.foreach(
            use("as"),
            "an",
            builder.sequence(
                builder.push(use("parameter_names"), use("an")),
                builder.push(use("ptypes"), builder.call_method(use("pts"), "get", use("an"))),
            ),
        ),
        stage_push(builder.let("__r", generator.await_("run_call", use("c"), sql, use("__oids"), use("__cols")))),
        # the outputs: each its decoder (`row_make(r, i, sql)` reads them)
        builder.let("rm", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())),
        builder.let("rents", builder.list_new(entry_type)),
        builder.let("oi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.field(use("r"), "returns"),
            "pc",
            builder.sequence(
                builder.let("od", codec(_codec_key(builder, builder.field(use("pc"), "type")))),
                builder.let("on", builder.field(use("pc"), "name")),
                builder.call_method(
                    use("rm"), "put", builder.tuple(_key_of(builder, use("on")), builder.field(use("od"), "result"))
                ),
                builder.push(
                    use("rents"), expression_entry(builder.stage(builder.lower(use("on"))), builder.stage(decode_call))
                ),
                builder.increment(builder.field(use("oi"), "v")),
            ),
        ),
        # the result staged by res count, then the coroutine of that result type (none: no result, no row)
        builder.match_of(
            builder.field(use("r"), "res_count"),
            "__rc",
            None,
            ("none", finish(use("type_void"))),
            ("one", one),
            ("maybe_one", maybe_one),
            ("many", many),
        ),
    ]
    failed_statement = _fail(
        builder, label, builder.concatenate(use("qname"), builder.string(": "), builder.join(use("r"), "; "))
    )
    per_query = [
        builder.let("qname", builder.field(use("qe"), "key")),
        builder.let("qin", builder.field(use("qe"), "value")),
        builder.match_of(
            builder.field(use("qin"), "query"),
            "r",
            None,
            ("ok", builder.sequence(*ok_statements)),
            ("err", failed_statement),
        ),
    ]
    statements.append(builder.let("entries", builder.list_new(entry_type)))
    statements.append(builder.foreach(use("k_queries"), "qe", builder.sequence(*per_query)))
    return statements, builder.call(
        builder.eval_builtin("expr_record"),
        builder.record(entry("loc", loc(builder)), entry("entries", use("entries"))),
    )


def _version_key(builder, number):
    """Host expression: the constkey `v<num>` of the version number `num` (a host long): its variant's name."""
    return _key_of(builder, builder.concatenate(builder.string("v"), builder.to_string(number)))


def _version_lets(builder, versions):
    """Host statements binding `version` to the type of the enumeration of the versions `versions` (a host list of
    good_ormning_pg.atz's `migration_version` records): enum_llvm.atz's `type` over the constant tuple of the keys
    `v<N>` in the list's order (the keys staged into a tuple expression evaluated in the host's own context,
    `_host_lets`, the enumeration made the same way)."""
    use = builder.use
    keys_tuple = builder.call(
        builder.eval_builtin("expr_tuple"), builder.record(entry("loc", loc(builder)), entry("elements", use("vkeys")))
    )
    made = builder.stage(
        builder.call(lower_times(builder, builder.field(use("enum"), "type"), 2), graft(builder, use("vtup")))
    )
    key = builder.stage(builder.lower(_version_key(builder, builder.field(use("vn"), "version"))))
    return [
        builder.let("vkeys", builder.list_new(builder.module_builder.types_expr())),
        builder.foreach(versions, "vn", builder.push(use("vkeys"), key)),
        builder.let("vtup", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), keys_tuple))),
        builder.let("vcv", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), made))),
        *const_argument(
            builder, LABEL + ".versions", use("vcv"), ("record", [("type", "type")]), "ven", fail=fail_module(builder)
        ),
        builder.let("version", builder.field(use("ven"), "type")),
    ]


def _migration_ok(builder, label, result):
    """Host expression: the `migration` record of the `migration_res` host value `res`; a failed build throws the
    function's compile error with the build's messages."""
    failed = module_fail(
        builder,
        loc(builder),
        builder.concatenate(builder.string(label + ": the migration: "), builder.join(builder.use("mr"), "; ")),
    )
    return builder.match_of(result, "mr", None, ("ok", builder.use("mr")), ("err", failed))


def _versions_body(builder):
    """`versions(migration_res)` (a host function): its statements, returning the version enumeration's type."""
    use = builder.use
    statements = _lets(builder)
    statements.append(builder.let("k_migration", use("arg")))
    # the enumeration is made in the host's own context: a block of its own after the argument was read
    host_statements = _host_lets(builder)
    host_statements.append(builder.let("mg", _migration_ok(builder, LABEL + ".versions", use("k_migration"))))
    host_statements += _version_lets(builder, builder.field(use("mg"), "versions"))
    statements.append(
        builder.return_(
            builder.module_builder.labeled(
                "__h", builder.sequence(*host_statements, builder.module_builder.return_to("__h", use("version")))
            )
        )
    )
    return statements


def _host_lets(builder):
    """Host statements binding `arg` to the host's own `{xx, loc}` context (`xx(e)`, `loc(e)`: this module's location)
    in a host function's body making types or composing bodies: in a block of its own, after the function's argument
    (`arg` too) was read."""
    return [
        builder.let("hloc", builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))),
        builder.let("arg", builder.record(entry("xx", runtime_xx(builder)), entry("loc", builder.use("hloc")))),
    ]


def _callback_check(builder, fail):
    """Host statement: the callback's declared type (`k_callback`, when some) is `(version, pg_conn_mut) -> void
    throws error`, else `fail`."""
    use = builder.use
    host_xx = xx(builder)
    callback_parts = use("cp")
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
                    builder, host_xx, builder.call_method(parameters, "get", builder.int_of(1)), use("pg_conn_mut")
                ),
                and_bool(
                    builder,
                    is_equal(builder, host_xx, builder.field(callback_parts, "ret"), use("type_void")),
                    opt_types_same(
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
        builder.string(" is not (version, connection) -> void throws the runtime's error, ("),
        type_description(builder, use("version")),
        builder.string(", "),
        type_description(builder, use("pg_conn_mut")),
        builder.string(") -> void throws "),
        type_description(builder, use("error")),
    )
    return builder.match_of(
        use("k_callback"),
        "cb",
        None,
        (
            "some",
            builder.sequence(
                builder.let(
                    "cp_o",
                    builder.call(
                        builder.field(use("lib"), "h_fn_parts"),
                        builder.record(entry("xx", host_xx), entry("ty", builder.field(use("cb"), "ty"))),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(use("cp_o"), "is_some")),
                    fail(builder.string("the callback is not a coroutine (its `ty` is not a function type)")),
                ),
                builder.let("cp", builder.field(use("cp_o"), "value")),
                builder.if_only(
                    builder.not_(fits),
                    fail(
                        builder.concatenate(
                            builder.string("the callback's type "),
                            type_description(builder, builder.field(use("cb"), "ty")),
                            wanted,
                        )
                    ),
                ),
            ),
        ),
        ("none", builder.sequence()),
    )


def _migration_body(builder):
    """`migration({rt, migration, version, callback})` (a host function): its statements, returning the host record
    `{migrate, get_schema_version}`."""
    generator = _Generator(builder)
    kit = generator.kit
    use = builder.use
    io = tasks.Io(builder, kit)
    label = LABEL + ".migration"
    expression_type = builder.module_builder.types_expr()
    statements = _lets(builder)
    statements += [
        builder.let("k_rt", argument(builder, "rt")),
        builder.let("k_migration", argument(builder, "migration")),
        builder.let("k_callback", argument(builder, "callback")),
    ]
    statements.append(builder.let("version", argument(builder, "version")))
    statements += _dynamic_members(builder)
    # the rest in a block of its own: `arg` is the host's own context there (the type checks, the composed bodies)
    host_statements = _host_lets(builder)

    def fail(message):
        return module_fail(builder, loc(builder), builder.concatenate(builder.string(label + ": "), message))

    def migration_field(name):
        return builder.field(use("mg"), name)

    version_number = builder.field(use("mv"), "version")
    newer = kit.less(use("ver"), kit.number(builder.lower(version_number), "type_i64"))
    i64_encode = builder.lower(builder.field(builder.call_method(use("codecs"), "get", builder.string("i64")), "enc"))
    set_version = kit.if_(
        newer,
        builder.let("__vt", generator.owned_text("s_set")),
        builder.let("__vo", generator.call("pg_oids_new", builder.tuple())),
        builder.call(builder.field(use("__vo"), "push"), kit.number(20, "type_i32")),
        builder.let("__vc", generator.call("pg_columns_new", builder.tuple())),
        builder.call(
            builder.field(use("__vc"), "push"),
            builder.call(i64_encode, kit.number(builder.lower(version_number), "type_i64")),
        ),
        builder.let("__vr", generator.await_("run_call", use("c"), use("__vt"), use("__vo"), use("__vc"))),
    )
    # the callback awaited in place on the version's variant (the enumeration's constant at the version's index, as
    # its constructors make it: a constant integer in range) and the connection (lent for the await)
    variant = builder.module_builder.as_(builder.lower(builder.field(use("vi"), "v")), builder.lower(use("version")))
    callback_call = builder.call(builder.lower(builder.field(use("cb"), "call")), builder.tuple(variant, use("c")))
    latest = kit.number(builder.lower(builder.field(use("latest"), "v")), "type_i64")
    host_statements += [
        builder.let("mg", _migration_ok(builder, label, use("k_migration"))),
        _callback_check(builder, fail),
        *[
            _c_string(
                builder,
                "s_" + statement_name,
                builder.string("gopu_m_" + statement_name),
                migration_field(statement_name),
            )
            for statement_name in ["lock", "unlock", "get_version", "set_version"]
        ],
        builder.let("s_set", use("s_set_version")),
        builder.let("string_get", use("s_get_version")),
        # the init statements (both coroutines start with them)
        builder.let("inits", builder.list_new(expression_type)),
        builder.let("ii", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            migration_field("init"),
            "is",
            builder.sequence(
                _c_string(
                    builder,
                    "cs",
                    builder.concatenate(
                        builder.string("gopu_m_init_"), builder.to_string(builder.field(use("ii"), "v"))
                    ),
                    use("is"),
                ),
                builder.increment(builder.field(use("ii"), "v")),
                _push_stage(builder, "inits", builder.let("__it", generator.owned_text("cs"))),
                _push_stage(builder, "inits", builder.let("__ir", generator.execute("__it"))),
            ),
        ),
        # the steps over the database's version `ver`: per newer version, its statements, the version set, the callback
        builder.let("steps", builder.list_new(expression_type)),
        builder.let(
            "latest",
            builder.record(
                entry("v", builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()))
            ),
        ),
        builder.let("vi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            migration_field("versions"),
            "mv",
            builder.sequence(
                builder.module_builder.set(builder.field(use("latest"), "v"), version_number),
                builder.let("si", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    builder.field(use("mv"), "statements"),
                    "st",
                    builder.sequence(
                        _c_string(
                            builder,
                            "cs",
                            builder.concatenate(
                                builder.string("gopu_m_"),
                                builder.to_string(version_number),
                                builder.string("_"),
                                builder.to_string(builder.field(use("si"), "v")),
                            ),
                            use("st"),
                        ),
                        builder.increment(builder.field(use("si"), "v")),
                        _push_stage(
                            builder,
                            "steps",
                            kit.if_(
                                newer,
                                builder.let("__st", generator.owned_text("cs")),
                                builder.let("__sr", generator.execute("__st")),
                            ),
                        ),
                    ),
                ),
                _push_stage(builder, "steps", set_version),
                builder.match_of(
                    use("k_callback"),
                    "cb",
                    None,
                    ("some", _push_stage(builder, "steps", kit.if_(newer, callback_call))),
                    ("none", builder.sequence()),
                ),
                builder.increment(builder.field(use("vi"), "v")),
            ),
        ),
        _host_dependency(
            builder,
            "steps_co",
            "coroutine_dependency",
            builder.string("gopu_migrate_steps"),
            _strings(builder, builder.string("c"), builder.string("ver")),
            _host_function_type(builder, _types(builder, use("pg_conn_mut"), use("type_i64")), use("type_void")),
            _sequence_expression(builder, "steps"),
        ),
    ]
    # migrate(c): the init statements, then the crate's locked loop

    def rolled_back(body_):
        """`body_` (a statement or value) inside the transaction: a failure in it sends `rollback`, then is rethrown
        (what tokio's `Transaction` drop does when `?` leaves)."""
        return builder.module_builder.try_catch_finally(
            body_,
            (
                "__me",
                generator.lower_use("error"),
                builder.sequence(
                    *generator.run_text("s_rollback", "__mr"),
                    builder.call(
                        builder.lower(builder.field(use("lib"), "throw")),
                        builder.call_method_no_argument(use("__me"), "move"),
                    ),
                ),
            ),
            None,
        )

    lock_loop = kit.loop(
        "lk",
        *generator.run_text("s_begin", "__b"),
        builder.let("__l_t", generator.owned_text("s_lock")),
        builder.let("__l", rolled_back(generator.execute("__l_t"))),
        kit.if_(
            kit.equal(builder.field(builder.field(use("__l"), "rows"), "len"), generator.usize(0)),
            *generator.run_text("s_rollback", "__rb"),
            builder.let("__sl", io.executor_call("stream_loop", builder.field(use("c"), "stream"))),
            builder.let(
                "__w",
                io.await_operation(io.executor_call("sleep", use("__sl"), kit.number(RETRY_MILLISECONDS, "type_u64"))),
            ),
            kit.continue_("lk"),
        ),
        rolled_back(
            builder.sequence(
                builder.let("__v", generator.decode_i64("__l", "__l_t")),
                kit.if_(kit.greater(use("__v"), latest), generator.throw("version", latest=latest, found=use("__v"))),
                builder.call(
                    builder.lower(builder.field(use("steps_co"), "call")), builder.tuple(use("c"), use("__v"))
                ),
                *generator.run_text("s_unlock", "__u"),
                *generator.run_text("s_commit", "__cm"),
                builder.sequence(),
            )
        ),
        kit.break_("lk"),
    )
    none = generator.call("i64_none", builder.tuple())
    get_version = builder.return_(
        builder.module_builder.labeled(
            "gv",
            builder.sequence(
                *generator.run_text("string_get", "__g"),
                kit.if_(
                    kit.equal(builder.field(builder.field(use("__g"), "rows"), "len"), generator.usize(0)),
                    builder.module_builder.return_to("gv", none),
                ),
                builder.let("__gv", generator.decode_i64("__g", "__g_t")),
                builder.module_builder.return_to(
                    "gv",
                    builder.if_else(
                        kit.equal(use("__gv"), kit.number(-1, "type_i64")),
                        none,
                        generator.call("i64_some", use("__gv")),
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
            builder.foreach(use("inits"), "ie", builder.push(use("body_" + name), use("ie"))),
            _push_stage(builder, "body_" + name, last),
            _host_dependency(
                builder,
                name,
                "coroutine_dependency",
                builder.string("gopu_" + name),
                _strings(builder, builder.string("c")),
                _host_function_type(builder, _types(builder, use("pg_conn_mut")), return_type),
                _sequence_expression(builder, "body_" + name),
            ),
        ]
    made = builder.record(entry("migrate", use("migrate")), entry("get_schema_version", use("get_schema_version")))
    statements.append(
        builder.return_(
            builder.module_builder.labeled(
                "__h", builder.sequence(*host_statements, builder.module_builder.return_to("__h", made))
            )
        )
    )
    return statements


def const_function(builder, top, label, name, statements, staged):
    """The const function `name` (`label` its qualified name; its binding `<name>_b`, in the definition set `d`) over
    the host statements `x`, yielding the constant `staged` evaluates to; it declares the module-level exception
    type (the dependencies' misuse)."""
    top.append(builder.let(name + "_b", builder.call_method(builder.use("d"), "const_func", builder.string(label))))
    result = return_method(
        builder,
        ok_code_value(
            builder, unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), staged))
        ),
    )
    top.append(
        builder.call_method(
            builder.use(name + "_b"),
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
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("ex", builder.import_local("executor", "executor_uv.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("type_u8", builder.field(builder.use("lib"), "u8")))
    tasks.bind_text(builder, top)
    top.append(builder.let("gop", builder.import_local("gop", pg.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    statements, members = _dynamic_body(builder)
    const_function(
        builder,
        top,
        LABEL + ".runtime",
        "dynamic",
        statements,
        builder.stage(builder.lower(builder.record(*[entry(member, builder.use(member)) for member in members]))),
    )
    statements, staged = _queries_body(builder)
    const_function(builder, top, LABEL + ".queries", "queries", statements, staged)
    # versions and migration: host functions over the application's values (the migration's build result; its
    # coroutine as an option of a coroutine record, `callback_t`)
    migration_type = builder.field(builder.use("gop"), "migration_res", "type")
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
    coroutine_type = co_record_t(builder)
    top.append(
        builder.let("callback_t", builder.module_builder.call(builder.module_builder.types_option(), coroutine_type))
    )
    # `rt` as the host record a constant function's result is (`run`: a whole coroutine record, which the const_arg
    # spec reads a part of)
    dynamic_type = builder.record(
        *[
            entry(name, co_record_const_t(builder) if name == "run" else spec_type(builder, member_spec))
            for name, member_spec in DYNAMIC_SPEC
        ]
    )
    migration_argument_type = builder.record(
        entry("rt", dynamic_type),
        entry("migration", migration_type),
        entry("version", builder.module_builder.eval_type()),
        entry("callback", builder.use("callback_t")),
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
    top.append(builder.finish(builder.use("d")))
    exported = [entry(name, builder.field(builder.use(name + "_b"), "func")) for name in ["runtime", "queries"]]
    names = ["versions", "migration", "callback_t"]
    top.append(builder.return_(builder.record(*exported, *[entry(name, builder.use(name)) for name in names])))
    return top
