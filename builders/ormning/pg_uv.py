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
_TG = TargetLlvm()

# the members of the postgres_uv client the runtime takes (`pg_<name>` in its body)
PG_SPEC = [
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
CODEC_NAMES = [s + b for b in BASES for s in SHAPES]
CODEC_SPEC = ("record", [("param", "type"), ("result", "type"), ("enc", "wrapper"), ("dec", "wrapper"), ("oid", "int")])
# the good-ormning prim -> the codec base
PRIM_BASES = {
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
RT_SPEC = [
    *[("pg_" + n, s) for n, s in PG_SPEC],
    ("result_ref", "type"),
    ("error", "type"),
    *[("ek_" + k, "wrapper") for k in ERROR_KINDS],
    ("text_copy", "wrapper"),
    ("run", ("record", [("call", "wrapper")])),
    ("i64_some", "wrapper"),
    ("i64_none", "wrapper"),
    *[(n, "wrapper") for n, _ in STATIC_SQL],
    ("codecs", ("map", CODEC_SPEC)),
]
PRIMS = ["i8", "u8", "i16", "i32", "i64", "u32", "u64", "f32", "f64", "i1", "usize", "void"]
# 2000-01-01 (postgres' timestamp epoch) in microseconds since 1970-01-01
PG_EPOCH_US = 946684800000000
# the jiff functions and types the time codecs use: binding -> jiff_llvm.atz export
JIFF_PARTS = {
    "t_time": "timestamp",
    "t_offset": "offset",
    "jf_as_us": "timestamp_as_microsecond",
    "jf_from_us": "timestamp_from_microsecond",
}
# the migration lock's retry wait (the crate's)
RETRY_MS = 100


class _Gen:
    """Staged code in the const functions' bodies (`Kit` depth 1: the bodies' host locals are lowered in)."""

    def __init__(self, builder):
        self.builder = builder
        self.k = Kit(builder, 1)

    def lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def call(self, name, *args):
        builder = self.builder
        return builder.call(self.lo(name), args[0] if len(args) == 1 else builder.tuple(*args))

    def await_(self, co, *args):
        """The coroutine `co` (the host local of its `call`) awaited in place."""
        builder = self.builder
        return builder.call(self.lo(co), args[0] if len(args) == 1 else builder.tuple(*args))

    def exec_(self, text):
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

    def us(self, n):
        return self.k.number(n, "type_usize")

    def throw(self, kind, **fields):
        builder = self.builder
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "throw")),
            builder.call(self.lo("ek_" + kind), builder.record(*[entry(k_, v) for k_, v in fields.items()])),
        )

    def throw_at(self, kind, **fields):
        """A decoding failure of the column `j` of the query `sql` (both bindings)."""
        builder = self.builder
        return self.throw(kind, sql=self.call("text_copy", builder.use("sql")), column=builder.use("j"), **fields)

    def owned_text(self, cs):
        """A new owned byte vec of the text dependency host local `cs`."""
        builder = self.builder
        k = self.k
        return builder.module_builder.labeled(
            "__tb",
            builder.sequence(
                builder.let("__tb_b", self.call("pg_buf_new", builder.tuple())),
                builder.call(
                    builder.field(builder.use("__tb_b"), "extend"),
                    builder.module_builder.as_(
                        builder.tuple(k.c_string(cs), k.c_string_length(cs)), self.lo("ex_str_of")
                    ),
                ),
                builder.module_builder.return_to(
                    "__tb", builder.call_method_no_argument(builder.use("__tb_b"), "move")
                ),
            ),
        )

    def run_text(self, cs, bind):
        """Statements (a list): the text dependency host local `cs` run on `c`, its result bound as `bind`."""
        builder = self.builder
        return [builder.let(bind + "_t", self.owned_text(cs)), builder.let(bind, self.exec_(bind + "_t"))]

    def be(self, b, at, n):
        """The `n` bytes of the byte vec `b` from `at` as a big endian u64."""
        return self.call("be_get", b, at, n)

    def put(self, b, x, n):
        """Statement: the low `n` bytes of the u64 `x` pushed onto `b`, big endian."""
        return self.call("be_put", b, x, self.us(n))

    def any_eq(self, x, values_):
        k = self.k
        return eq_any(self.builder, x, [k.number(v, "type_i32") for v in values_], k.or_)

    def dec_i64(self, r, sql):
        """Column 0 of row 0 of the result binding `r` (the statement `sql`) as an i64."""
        builder = self.builder
        f = builder.lower(
            builder.field(builder.call_method(builder.use("codecs"), "get", builder.string("i64")), "dec")
        )
        return builder.call(f, builder.tuple(builder.use(r), self.us(0), self.us(0), builder.use(sql)))


def _fn_t(builder, params, ret):
    return builder.call(
        builder.field(builder.use("lib"), "fn_throws"),
        builder.record(
            entry("parameters", builder.tuple(*[builder.use(t_) for t_ in params])),
            entry("ret", builder.use(ret)),
            entry("throws", builder.use("error")),
        ),
    )


def _dep(builder, x, name, params, ret, body_, coro=False):
    """A dependency of the runtime (a function, labeled `fn`; or a coroutine): `params` (name, type binding) pairs."""
    x.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use("lib"), "coro_dep" if coro else "func_dep"),
                builder.record(
                    entry("name", builder.string("gopu_" + name)),
                    entry("parameters", builder.tuple(*[builder.string(n) for n, _ in params])),
                    entry("ty", _fn_t(builder, [t_ for _, t_ in params], ret)),
                    entry("body", builder.stage(body_ if coro else builder.module_builder.labeled("fn", body_))),
                ),
            ),
        )
    )


def _scratch(g, uint):
    """Statements binding `__sm`, a zeroed stack block a float's bits go through, and `__sp`, its address as a pointer
    to the unsigned integer `uint`; and the pointer as one to a type named by its suffix (`f32`, `f64`)."""
    builder = g.builder
    lets = [
        builder.let(
            "__sm", builder.call(builder.lower(builder.field(builder.use("values"), "zero")), g.lo("t_scratch"))
        ),
        builder.let(
            "__sp",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "address_of")),
                builder.record(entry("value", builder.use("__sm")), entry("to", g.lo("t_p" + uint))),
            ),
        ),
    ]
    return lets, lambda t_: convert(builder, g.lo("pointer_cast"), builder.use("__sp"), g.lo("t_p" + t_))


def _put_body(g, base):
    """The body of `put_<base>(o, x)`: the binary form of `x` pushed onto the byte vec `o`."""
    builder = g.builder
    k = g.k
    v = builder.use
    if base in ("text", "bytes"):
        return builder.call(
            builder.field(v("o"), "extend"), builder.call(builder.field(v("x"), "slice"), builder.tuple())
        )
    if base == "bool":
        return builder.call(
            builder.field(v("o"), "push"), builder.if_else(v("x"), k.number(1, "type_u8"), k.number(0, "type_u8"))
        )
    if base == "time":
        us_ = k.subtract(g.call("jf_as_us", v("x")), k.number(PG_EPOCH_US, "type_i64"))
        return g.put(v("o"), k.wrap(us_, "type_u64"), 8)
    if base == "fixed":
        return g.call("put_time", v("o"), builder.field(v("x"), "timestamp"))
    if base in ("f32", "f64"):
        uint = "u32" if base == "f32" else "u64"
        lets, as_ = _scratch(g, uint)
        return builder.sequence(
            *lets,
            builder.module_builder.set(pointer_at(builder, as_(base), builder.number(0)), v("x")),
            builder.let("__bits", pointer_at(builder, v("__sp"), builder.number(0))),
            g.put(v("o"), k.wrap(builder.module_builder.as_(v("__bits"), g.lo("t_" + uint)), "type_u64"), SIZES[base]),
        )
    return g.put(v("o"), k.wrap(v("x"), "type_u64"), SIZES[base])


def _get_body(g, base):
    """The body of `get_<base>(b, at, n, sql, j)`: the value of the `n` bytes of `b` from `at` (column `j`)."""
    builder = g.builder
    k = g.k
    v = builder.use
    out = []
    if base in SIZES:
        out.append(k.if_(k.not_equal(v("n"), g.us(SIZES[base])), g.throw_at("length")))
    raw = g.be(v("b"), v("at"), v("n"))
    i64 = lambda n: k.number(n, "type_i64")  # noqa: E731
    if base in ("text", "bytes"):
        sub = builder.call(
            builder.field(builder.call(builder.field(v("b"), "slice"), builder.tuple()), "sub"),
            builder.tuple(v("at"), k.add(v("at"), v("n"))),
        )
        out += [
            builder.let("o", g.call("pg_buf_new", builder.tuple())),
            builder.call(builder.field(v("o"), "extend"), sub),
            k.return_(builder.call_method_no_argument(v("o"), "move")),
        ]
    elif base == "bool":
        out.append(k.return_(k.not_equal(builder.call(builder.field(v("b"), "at"), v("at")), k.number(0, "type_u8"))))
    elif base == "u32":
        out += [
            builder.let("w", k.wrap(raw, "type_i64")),
            k.if_(k.or_(k.less(v("w"), i64(0)), k.greater(v("w"), i64(4294967295))), g.throw_at("range")),
            k.return_(k.wrap(v("w"), "type_u32")),
        ]
    elif base == "time":
        made = g.call("jf_from_us", k.add(k.wrap(raw, "type_i64"), i64(PG_EPOCH_US)))
        out.append(builder.match_of(made, "__t", None, ("ok", k.return_(v("__t"))), ("err", g.throw_at("range"))))
    elif base == "fixed":
        ts = g.call("get_time", v("b"), v("at"), v("n"), v("sql"), v("j"))
        offset = builder.module_builder.as_(builder.record(entry("seconds", k.number(0, "type_i32"))), g.lo("t_offset"))
        out.append(
            k.return_(
                builder.module_builder.as_(
                    builder.record(entry("timestamp", ts), entry("offset", offset)), g.lo("t_fixed")
                )
            )
        )
    elif base in ("f32", "f64"):
        uint = "u32" if base == "f32" else "u64"
        lets, as_ = _scratch(g, uint)
        out += [
            *lets,
            builder.module_builder.set(pointer_at(builder, v("__sp"), builder.number(0)), k.wrap(raw, "t_" + uint)),
            builder.let("__f", pointer_at(builder, as_(base), builder.number(0))),
            k.return_(builder.module_builder.as_(v("__f"), g.lo("t_" + base))),
        ]
    else:
        out.append(k.return_(k.wrap(raw, BASES[base][0])))
    return builder.sequence(*out)


def _elem_put(g, base, b, x):
    """Statements: the array element `x` (its length, then its bytes) pushed onto `b`."""
    builder = g.builder
    return [
        builder.let("__element_type", g.call("pg_buf_new", builder.tuple())),
        g.call("put_" + base, builder.use("__element_type"), x),
        g.put(b, g.k.wrap(builder.field(builder.use("__element_type"), "len"), "type_u64"), 4),
        builder.call(
            builder.field(b, "extend"),
            builder.call(builder.field(builder.use("__element_type"), "slice"), builder.tuple()),
        ),
    ]


def _enc_body(g, shape, base):
    """The body of `enc_<shape><base>(x)`: the parameter `x` as a `Column`."""
    builder = g.builder
    k = g.k
    v = builder.use
    b = v("b")
    new_b = builder.let("b", g.call("pg_buf_new", builder.tuple()))
    done = k.return_(g.call("pg_column_value", builder.call_method_no_argument(b, "move")))
    if shape == "":
        return builder.sequence(new_b, g.call("put_" + base, b, v("x")), done)
    if shape == "opt_":
        return builder.match_of(
            v("x"),
            "xv",
            None,
            ("none", k.return_(g.call("pg_column_null", builder.tuple()))),
            ("some", builder.sequence(new_b, g.call("put_" + base, b, v("xv")), done)),
        )
    elem = builder.call(builder.field(v("x"), "at"), v("i"))
    if shape == "arr_":
        put_elem = builder.sequence(*_elem_put(g, base, b, elem))
    else:
        put_elem = builder.match_of(
            elem,
            "ev",
            None,
            ("none", g.put(b, k.number(4294967295, "type_u64"), 4)),
            ("some", builder.sequence(*_elem_put(g, base, b, v("ev")))),
        )
    u64 = lambda n: k.number(n, "type_u64")  # noqa: E731
    eoid = u64(BASES[base][2])
    return builder.sequence(
        new_b,
        builder.let("n", builder.field(v("x"), "len")),
        # an empty array: no dimensions
        k.if_(k.equal(v("n"), g.us(0)), g.put(b, u64(0), 4), g.put(b, u64(0), 4), g.put(b, eoid, 4), done),
        # one dimension (the has-null flag 0: the server derives it), its size and lower bound 1, the elements
        *[g.put(b, x_, 4) for x_ in [u64(1), u64(0), eoid, k.wrap(v("n"), "type_u64"), u64(1)]],
        builder.let("i", g.us(0)),
        k.loop("l", k.if_(k.equal(v("i"), v("n")), k.break_("l")), put_elem, k.set(v("i"), k.add(v("i"), g.us(1)))),
        done,
    )


def _dec_array(g, shape, base, get):
    """The decoding of an array column (`cv`, its bytes) into a vec."""
    builder = g.builder
    k = g.k
    v = builder.use
    bl = v("bl")
    i32 = lambda n: k.number(n, "type_i32")  # noqa: E731
    i32_at = lambda at: k.wrap(g.be(v("cv"), at, g.us(4)), "type_i32")  # noqa: E731
    if shape == "arr_opt_":
        some = lambda x_: g.call("o_" + base + "_some", x_)  # noqa: E731
        elem_null = builder.call(builder.field(v("out"), "push"), g.call("o_" + base + "_none", builder.tuple()))
    else:
        some = lambda x_: x_  # noqa: E731
        elem_null = g.throw_at("null")
    return builder.sequence(
        builder.let("bl", builder.field(v("cv"), "len")),
        k.if_(k.less(bl, g.us(12)), g.throw_at("array")),
        builder.let("nd", i32_at(g.us(0))),
        builder.let("eo", i32_at(g.us(8))),
        builder.let("out", g.call(("vo_" if shape == "arr_opt_" else "v_") + base + "_new", builder.tuple())),
        k.if_(k.equal(v("nd"), i32(0)), k.return_(builder.call_method_no_argument(v("out"), "move"))),
        k.if_(k.or_(k.not_equal(v("nd"), i32(1)), k.less(bl, g.us(20))), g.throw_at("array")),
        k.if_(builder.not_(g.any_eq(v("eo"), BASES[base][4])), g.throw_at("oid", oid=v("eo"))),
        builder.let("cnt", i32_at(g.us(12))),
        k.if_(k.less(v("cnt"), i32(0)), g.throw_at("array")),
        builder.let("n", k.wrap(v("cnt"), "type_usize")),
        builder.let("pos", g.us(20)),
        builder.let("ei", g.us(0)),
        k.loop(
            "l",
            k.if_(k.equal(v("ei"), v("n")), k.break_("l")),
            k.if_(k.greater(k.add(v("pos"), g.us(4)), bl), g.throw_at("array")),
            builder.let("el", i32_at(v("pos"))),
            k.set(v("pos"), k.add(v("pos"), g.us(4))),
            k.if_else(
                k.equal(v("el"), i32(-1)),
                elem_null,
                builder.sequence(
                    k.if_(k.less(v("el"), i32(0)), g.throw_at("array")),
                    builder.let("ln", k.wrap(v("el"), "type_usize")),
                    k.if_(k.greater(k.add(v("pos"), v("ln")), bl), g.throw_at("array")),
                    builder.call(builder.field(v("out"), "push"), some(get(v("pos"), v("ln")))),
                    k.set(v("pos"), k.add(v("pos"), v("ln"))),
                ),
            ),
            k.set(v("ei"), k.add(v("ei"), g.us(1))),
        ),
        k.return_(builder.call_method_no_argument(v("out"), "move")),
    )


def _dec_body(g, shape, base):
    """The body of `dec_<shape><base>(r, i, j, sql)`: column `j` of row `i` of the result `r` (of the query `sql`)."""
    builder = g.builder
    k = g.k
    v = builder.use
    get = lambda at, n: g.call("get_" + base, v("cv"), at, n, v("sql"), v("j"))  # noqa: E731
    accept = BASES[base][5] if shape.startswith("arr") else BASES[base][4]
    column = builder.call(
        builder.field(
            builder.field(builder.call(builder.field(builder.field(v("r"), "rows"), "at"), v("i")), "columns"), "at"
        ),
        v("j"),
    )
    null = k.return_(g.call("o_" + base + "_none", builder.tuple())) if shape == "opt_" else g.throw_at("null")
    whole = get(g.us(0), builder.field(v("cv"), "len"))
    value = {
        "": lambda: k.return_(whole),
        "opt_": lambda: k.return_(g.call("o_" + base + "_some", whole)),
        "arr_": lambda: _dec_array(g, shape, base, get),
        "arr_opt_": lambda: _dec_array(g, shape, base, get),
    }[shape]()
    return builder.sequence(
        builder.let(
            "ft", builder.field(builder.call(builder.field(builder.field(v("r"), "fields"), "at"), v("j")), "type_oid")
        ),
        k.if_(builder.not_(g.any_eq(v("ft"), accept)), g.throw_at("oid", oid=v("ft"))),
        builder.match_of(column, "cv", None, ("null", null), ("value", value)),
    )


def _lib_t(builder, bind, factory, arg):
    return builder.let(bind, builder.call(builder.field(builder.use("lib"), factory), arg))


def _runtime_body(builder):
    """`runtime(pg)`: the host statements and the names of the record it yields."""
    g = _Gen(builder)
    k = g.k
    v = builder.use
    x = [builder.let(n, builder.lower(builder.use(n))) for n in IMPORTS]
    x += const_argument(builder, LABEL + ".runtime", argument(builder, "argument"), ("record", PG_SPEC), "pg", "pg")
    for n, _ in PG_SPEC:
        x.append(builder.let("pg_" + n, builder.field(v("pg"), n)))
    x.append(builder.let("pg_query_params_call", builder.field(v("pg_query_params"), "call")))
    for n in PRIMS:
        x.append(builder.let("t_" + n, builder.field(v("lib"), n)))
    for n in ["u32", "u64", "f32", "f64"]:
        x.append(_lib_t(builder, "t_p" + n, "ptr", v("t_" + n)))
    x.append(builder.let("pointer_cast", builder.field(v("lib"), "pointer_cast")))
    w_field = builder.call(
        builder.field(v("lib"), "field"), builder.record(entry("key", builder.string("w")), entry("ty", v("type_i64")))
    )
    x.append(
        _lib_t(
            builder,
            "t_scratch",
            "struct",
            builder.record(entry("name", builder.string("gopu.scratch")), entry("fields", builder.tuple(w_field))),
        )
    )
    for bind, export in JIFF_PARTS.items():
        x.append(builder.let(bind, builder.field(v("jiff"), export)))
    x.append(
        _lib_t(
            builder,
            "t_fixed",
            "record",
            builder.record(entry("timestamp", v("t_time")), entry("offset", v("t_offset"))),
        )
    )
    x.append(
        builder.let(
            "result_ref",
            builder.call(
                builder.field(v("lt"), "ref"),
                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", v("pg_result"))),
            ),
        )
    )
    # the error
    x.append(
        builder.let(
            "ek_d",
            builder.call(
                builder.field(v("union"), "declare"), builder.tuple(*[builder.string(k_) for k_ in ERROR_KINDS])
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(_lib_t(builder, "ekp_" + kind, "record", builder.record(*[entry(n, v(t_)) for n, t_ in fields])))
        payloads.append(entry(kind, v("ekp_" + kind)))
    union_impl = builder.record(
        entry("union", builder.field(v("ek_d"), "raw")), entry("payloads", builder.record(*payloads))
    )
    x.append(builder.let("ek_i", builder.call(builder.field(v("union"), "impl"), union_impl)))
    x.append(builder.let("error", builder.field(v("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(
            builder.let(
                "ek_" + kind, builder.call(builder.field(builder.field(v("ek_i"), "make"), "get"), builder.string(kind))
            )
        )
    for name, text in STATIC_SQL:
        x.append(_cstr(builder, name, builder.string("gopu_" + name), builder.string(text)))
    # the types of each base: its value, parameter, option and vecs
    for base, (vt, owned, *_r) in BASES.items():
        x.append(builder.let("tv_" + base, v(vt)))
        x.append(builder.let("tp_" + base, v("pg_buf_ref") if owned else v(vt)))
        x.append(builder.let("o_" + base, builder.call(builder.field(v("option"), "type"), v(vt))))
        x.append(builder.let("v_" + base, builder.call(builder.field(v("vec"), "type"), v(vt))))
        x.append(
            builder.let(
                "vo_" + base, builder.call(builder.field(v("vec"), "type"), builder.field(v("o_" + base), "type"))
            )
        )
        for part in ["type", "ref", "some", "none"]:
            x.append(builder.let(f"o_{base}_{part}", builder.field(v("o_" + base), part)))
        for vn in ["v_", "vo_"]:
            for part in ["type", "ref", "new"]:
                x.append(builder.let(f"{vn}{base}_{part}", builder.field(v(vn + base), part)))
    x.append(builder.let("i64_some", v("o_i64_some")))
    x.append(builder.let("i64_none", v("o_i64_none")))
    copied = builder.call(
        builder.field(v("o"), "extend"), builder.call(builder.field(v("s"), "slice"), builder.tuple())
    )
    new_o = builder.let("o", g.call("pg_buf_new", builder.tuple()))
    _dep(
        builder,
        x,
        "text_copy",
        [("s", "pg_buf_ref")],
        "pg_buf",
        builder.sequence(new_o, copied, k.return_(builder.call_method_no_argument(v("o"), "move"))),
    )
    step = k.set(v("i"), k.add(v("i"), g.us(1)))
    byte = k.wrap(builder.call(builder.field(v("b"), "at"), k.add(v("at"), v("i"))), "type_u64")
    _dep(
        builder,
        x,
        "be_get",
        [("b", "pg_buf_ref"), ("at", "t_usize"), ("n", "t_usize")],
        "type_u64",
        builder.sequence(
            builder.let("r", k.number(0, "type_u64")),
            builder.let("i", g.us(0)),
            k.loop(
                "l",
                k.if_(k.equal(v("i"), v("n")), k.break_("l")),
                k.set(v("r"), k.or_(k.shift_left(v("r"), k.number(8, "type_u64")), byte)),
                step,
            ),
            k.return_(v("r")),
        ),
    )
    _dep(
        builder,
        x,
        "be_put",
        [("b", "pg_buf_mut"), ("x", "t_u64"), ("n", "t_usize")],
        "type_void",
        builder.sequence(
            builder.let("i", g.us(0)),
            k.loop(
                "l",
                k.if_(k.equal(v("i"), v("n")), k.break_("l")),
                builder.let(
                    "sh", k.wrap(k.multiply(k.subtract(k.subtract(v("n"), v("i")), g.us(1)), g.us(8)), "type_u64")
                ),
                builder.call(builder.field(v("b"), "push"), k.wrap(k.shift_right_unsigned(v("x"), v("sh")), "type_u8")),
                step,
            ),
        ),
    )
    # run((c, sql, oids, cols)): one statement through the extended protocol, a client failure thrown as `client`
    caught = g.throw(
        "client", sql=g.call("text_copy", v("sql")), error=builder.call_method_no_argument(v("__pe"), "move")
    )
    _dep(
        builder,
        x,
        "run",
        [("c", "pg_conn_mut"), ("sql", "pg_buf_ref"), ("oids", "pg_oids_ref"), ("cols", "pg_columns_ref")],
        "pg_result",
        builder.sequence(
            builder.module_builder.try_catch_finally(
                builder.return_(g.await_("pg_query_params_call", v("c"), v("sql"), v("oids"), v("cols"))),
                ("__pe", g.lo("pg_error"), caught),
                None,
            ),
        ),
        coro=True,
    )
    codecs = []
    for base in BASES:
        _dep(builder, x, "put_" + base, [("o", "pg_buf_mut"), ("x", "tp_" + base)], "type_void", _put_body(g, base))
        get_params = [("b", "pg_buf_ref"), ("at", "t_usize"), ("n", "t_usize"), ("sql", "pg_buf_ref"), ("j", "t_usize")]
        _dep(builder, x, "get_" + base, get_params, "tv_" + base, _get_body(g, base))
        owned = BASES[base][1]
        for shape in SHAPES:
            cn = shape + base
            param, result = {
                "": ("tp_" + base, "tv_" + base),
                "opt_": (f"o_{base}_ref" if owned else f"o_{base}_type", f"o_{base}_type"),
                "arr_": (f"v_{base}_ref", f"v_{base}_type"),
                "arr_opt_": (f"vo_{base}_ref", f"vo_{base}_type"),
            }[shape]
            _dep(builder, x, "enc_" + cn, [("x", param)], "pg_t_Column", _enc_body(g, shape, base))
            dec_params = [("r", "result_ref"), ("i", "t_usize"), ("j", "t_usize"), ("sql", "pg_buf_ref")]
            _dep(builder, x, "dec_" + cn, dec_params, result, _dec_body(g, shape, base))
            oid = BASES[base][3] if shape.startswith("arr") else BASES[base][2]
            fields = [("param", v(param)), ("result", v(result)), ("enc", v("enc_" + cn)), ("dec", v("dec_" + cn))]
            codecs.append(entry(cn, builder.record(*fields, entry("oid", builder.int_of(oid)))))
    x.append(builder.let("codecs", builder.record(*codecs)))
    return x, [n for n, _ in RT_SPEC]


def _lets(builder):
    """The start of a function body making coroutines: the imports lowered in, the primitive types (`t_<name>`)."""
    x = [builder.let(n, builder.lower(builder.use(n))) for n in IMPORTS]
    for n in PRIMS:
        x.append(builder.let("t_" + n, builder.field(builder.use("lib"), n)))
    # tasks.Io's awaits name the target `llvm`
    x.append(builder.let("llvm", builder.use("lib")))
    return x


def _rt_members(builder):
    """The runtime `k_rt`'s members bound by name (`codecs`: the host map of codecs by name)."""
    v = builder.use
    x = [builder.let(n, builder.field(v("k_rt"), n)) for n, _ in RT_SPEC]
    x.append(builder.let("run_call", builder.field(v("run"), "call")))
    return x


def _push_stage(builder, lst, expr):
    return builder.push(builder.use(lst), builder.stage(expr))


def _key_of(builder, s):
    return builder.module_builder.as_(s, builder.module_builder.types_constkey())


def _cstr(builder, bind, name, text):
    """Host statement: the text dependency `bind` (`name`, `text` host strings)."""
    return builder.let(
        bind,
        builder.call(
            builder.field(builder.use("lib"), "c_string_dependency"),
            builder.record(entry("name", name), entry("text", text)),
        ),
    )


def _h_fn_t(builder, params, ret):
    """Host expression: the throwing function type over the host list of parameter types `params`."""
    v = builder.use
    return builder.call(
        builder.field(v("lib"), "h_fn_throws"),
        builder.record(entry("parameters", params), entry("ret", ret), entry("throws", v("error"))),
    )


def _seq_expr(builder, stmts):
    """Host expression: the staged sequence of the host list of staged statements `stmts` (at `loc(e)`)."""
    return builder.call(
        builder.eval_builtin("expr_seq"),
        builder.record(
            entry("loc", loc(builder)), entry("exprs", builder.use(stmts)), entry("return_stop", builder.boolean(True))
        ),
    )


def _host_dep(builder, bind, factory, name, params, ty_, body_):
    """Host statement: the dependency `bind` made by the llvm module's `factory` (host values throughout)."""
    fields = builder.record(entry("name", name), entry("parameters", params), entry("ty", ty_), entry("body", body_))
    return builder.let(bind, builder.call(builder.field(builder.use("lib"), factory), fields))


def _strs(builder, *items):
    return builder.list_new(builder.module_builder.types_string(), *items)


def _types(builder, *items):
    return builder.list_new(builder.module_builder.eval_type(), *items)


def _fail(builder, label, msg):
    """Host statement: the const function's error result `<label>: <msg>`."""
    return return_method(
        builder, error_code_value(builder, loc(builder), builder.concatenate(builder.string(label + ": "), msg))
    )


def _codec_key(builder, ty):
    """Host expression: the codec name of the good-ormning type `ty` (a `type` record `{arr, opt, type: {custom,
    type: type_prim}}`): `<shape><base>`, the base by the prim variant, the shape by the `arr`/`opt` flags."""
    base = builder.match_of(
        builder.field(ty, "type", "type"),
        "__pp",
        None,
        *[(tag, builder.string_constant(b)) for tag, b in PRIM_BASES.items()],
    )
    shape = builder.if_else(
        builder.field(ty, "arr"),
        builder.if_else(builder.field(ty, "opt"), builder.string_constant("arr_opt_"), builder.string_constant("arr_")),
        builder.if_else(builder.field(ty, "opt"), builder.string_constant("opt_"), builder.string_constant("")),
    )
    return builder.concatenate(shape, base)


def _query_args(builder, order):
    """Host statements binding `as` to the names `p<i>` of the built query `r`'s parameters in the order of the
    coroutine's arguments: sorted by the position of their names in `order` (a host list of names), the unlisted ones
    first (the crate's `arg_order`)."""
    v = builder.use

    def pos(i):
        return builder.concatenate(builder.string("p"), builder.to_string(i))

    listed = builder.foreach(
        order,
        "on",
        builder.if_only(
            builder.equal(v("on"), builder.field(v("pa"), "name")), builder.increment(builder.field(v("ls"), "v"))
        ),
    )
    return [
        builder.let("as", _strs(builder)),
        builder.let("ai", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.field(v("r"), "args"),
            "pa",
            builder.sequence(
                builder.let("ls", builder.record(entry("v", builder.int_of(0)))),
                listed,
                builder.if_only(
                    builder.equal(builder.field(v("ls"), "v"), builder.int_of(0)),
                    builder.push(v("as"), pos(builder.field(v("ai"), "v"))),
                ),
                builder.increment(builder.field(v("ai"), "v")),
            ),
        ),
        builder.foreach(
            order,
            "on",
            builder.sequence(
                builder.let("aj", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    builder.field(v("r"), "args"),
                    "pa",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(v("on"), builder.field(v("pa"), "name")),
                            builder.push(v("as"), pos(builder.field(v("aj"), "v"))),
                        ),
                        builder.increment(builder.field(v("aj"), "v")),
                    ),
                ),
            ),
        ),
    ]


def _queries_body(builder):
    """`queries({rt, queries})`: the host statements and the staged record of the coroutines."""
    g = _Gen(builder)
    k = g.k
    v = builder.use
    label = LABEL + ".queries"
    expr_t = builder.module_builder.types_expr()
    entry_t = builder.module_builder.builtin("types", "expr_record_entry")
    q_t = builder.lower(builder.field(v("gop"), "query_res", "type"))
    q_spec = (
        "record",
        [("query", ("object", q_t)), ("order", ("tuple", "string", builder.module_builder.types_string()))],
    )
    x = _lets(builder)
    spec = ("record", [("rt", ("record", RT_SPEC)), ("queries", ("map", q_spec))])
    x += const_argument(builder, label, argument(builder, "argument"), spec, "k", "argument")
    x += _rt_members(builder)

    def stage_push(expr):
        return _push_stage(builder, "stmts", expr)

    def codec(ck):
        return builder.call_method(v("codecs"), "get", ck)

    def expression_entry(key, value):
        return builder.call(
            builder.eval_builtin("expr_record_entry"), builder.record(entry("key", key), entry("value", value))
        )

    def finish(ret_t):
        """The query's coroutine `gopu_<name>` (params, the staged statements, result `ret_t`) as its entry."""
        return builder.sequence(
            _host_dep(
                builder,
                "co",
                "coroutine_dependency",
                builder.concatenate(builder.string("gopu_"), v("qname")),
                v("parameter_names"),
                _h_fn_t(builder, v("ptypes"), ret_t),
                _seq_expr(builder, "stmts"),
            ),
            builder.push(
                v("entries"),
                expression_entry(builder.stage(builder.lower(v("qname"))), builder.stage(builder.lower(v("co")))),
            ),
        )

    sql = v("__sql")
    rows_len = builder.field(builder.field(v("__r"), "rows"), "len")
    row_of = lambda i: g.call("row_make", v("__r"), i, sql)  # noqa: E731
    col_index = k.number(builder.lower(builder.field(v("oi"), "v")), "type_usize")
    dec_call = builder.call(
        builder.lower(builder.field(v("od"), "dec")), builder.tuple(v("r"), v("i"), col_index, v("sql"))
    )
    param_use = builder.module_builder.scope_use_key(builder.lower(_key_of(builder, v("pn"))))

    # the row: one output and no `res_name` is the value itself, else a record by output name
    def record():
        return builder.if_else(
            builder.field(builder.field(v("r"), "res_name"), "is_some"),
            builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
            builder.not_(builder.equal(builder.field(builder.field(v("r"), "returns"), "len"), builder.int_of(1))),
        )

    first_out = builder.call_method(builder.field(v("r"), "returns"), "get", builder.int_of(0))

    def row_lets():
        """Host statements binding `row_t` and `row_make(r, i, sql)` (the row of the result `r`), for a res count
        with rows."""
        return [
            builder.let("rt_", record()),
            builder.let(
                "row_t",
                builder.if_else(
                    v("rt_"),
                    builder.call(builder.field(v("lib"), "h_record"), v("rm")),
                    builder.field(codec(_codec_key(builder, builder.field(first_out, "type"))), "result"),
                ),
            ),
            builder.let(
                "row_body",
                builder.if_else(
                    v("rt_"),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", v("rents"))),
                    ),
                    builder.field(builder.call_method(v("rents"), "get", builder.int_of(0)), "value"),
                ),
            ),
            _host_dep(
                builder,
                "row_make",
                "function_dependency",
                builder.concatenate(builder.string("gopu_row_"), v("qname")),
                _strs(builder, builder.string("r"), builder.string("i"), builder.string("sql")),
                _h_fn_t(builder, _types(builder, v("result_ref"), v("type_usize"), v("pg_buf_ref")), v("row_t")),
                v("row_body"),
            ),
        ]

    one = builder.sequence(
        *row_lets(),
        stage_push(
            k.if_(k.not_equal(rows_len, g.us(1)), g.throw("rows", sql=g.call("text_copy", sql), count=rows_len))
        ),
        stage_push(builder.return_(row_of(g.us(0)))),
        finish(v("row_t")),
    )
    maybe_one = builder.sequence(
        *row_lets(),
        builder.let("ro", builder.call(builder.field(v("option"), "type"), v("row_t"))),
        stage_push(
            builder.return_(
                builder.if_else(
                    k.equal(rows_len, g.us(0)),
                    builder.call(builder.lower(builder.field(v("ro"), "none")), builder.tuple()),
                    builder.call(builder.lower(builder.field(v("ro"), "some")), row_of(g.us(0))),
                )
            )
        ),
        finish(builder.field(v("ro"), "type")),
    )
    many = builder.sequence(
        *row_lets(),
        builder.let("rv", builder.call(builder.field(v("vec"), "type"), v("row_t"))),
        stage_push(builder.let("__o", builder.call(builder.lower(builder.field(v("rv"), "new")), builder.tuple()))),
        stage_push(builder.let("__i", g.us(0))),
        stage_push(
            k.loop(
                "rl",
                k.if_(k.equal(v("__i"), rows_len), k.break_("rl")),
                builder.call(builder.field(v("__o"), "push"), row_of(v("__i"))),
                k.set(v("__i"), k.add(v("__i"), g.us(1))),
            )
        ),
        stage_push(builder.return_(builder.call_method_no_argument(v("__o"), "move"))),
        finish(builder.field(v("rv"), "type")),
    )
    ok = [
        _cstr(builder, "cs", builder.concatenate(builder.string("gopu_q_"), v("qname")), builder.field(v("r"), "sql")),
        builder.let("ptypes", _types(builder, v("pg_conn_mut"))),
        builder.let("parameter_names", _strs(builder, builder.string("c"))),
        builder.let("stmts", builder.list_new(expr_t)),
        builder.let("pi", builder.record(entry("v", builder.int_of(0)))),
        stage_push(builder.let("__sql", g.owned_text("cs"))),
        stage_push(builder.let("__oids", g.call("pg_oids_new", builder.tuple()))),
        stage_push(builder.let("__cols", g.call("pg_columns_new", builder.tuple()))),
        # the statement's parameters `p0`.. ($1..): each its type oid and its binary value; the coroutine's
        # parameters are in the function's argument order (`as`)
        builder.let("pts", builder.map_new(builder.module_builder.types_string(), builder.module_builder.eval_type())),
        builder.foreach(
            builder.field(v("r"), "args"),
            "pa",
            builder.sequence(
                builder.let("cd", codec(_codec_key(builder, builder.field(v("pa"), "type")))),
                builder.let(
                    "pn", builder.concatenate(builder.string("p"), builder.to_string(builder.field(v("pi"), "v")))
                ),
                builder.increment(builder.field(v("pi"), "v")),
                builder.call_method(v("pts"), "put", builder.tuple(v("pn"), builder.field(v("cd"), "param"))),
                stage_push(
                    builder.call(
                        builder.field(v("__oids"), "push"),
                        builder.module_builder.as_(builder.lower(builder.field(v("cd"), "oid")), g.lo("type_i32")),
                    )
                ),
                stage_push(
                    builder.call(
                        builder.field(v("__cols"), "push"),
                        builder.call(builder.lower(builder.field(v("cd"), "enc")), param_use),
                    )
                ),
            ),
        ),
        *_query_args(builder, builder.field(v("qin"), "order")),
        builder.foreach(
            v("as"),
            "an",
            builder.sequence(
                builder.push(v("parameter_names"), v("an")),
                builder.push(v("ptypes"), builder.call_method(v("pts"), "get", v("an"))),
            ),
        ),
        stage_push(builder.let("__r", g.await_("run_call", v("c"), sql, v("__oids"), v("__cols")))),
        # the outputs: each its decoder (`row_make(r, i, sql)` reads them)
        builder.let("rm", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())),
        builder.let("rents", builder.list_new(entry_t)),
        builder.let("oi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.field(v("r"), "returns"),
            "pc",
            builder.sequence(
                builder.let("od", codec(_codec_key(builder, builder.field(v("pc"), "type")))),
                builder.let("on", builder.field(v("pc"), "name")),
                builder.call_method(
                    v("rm"), "put", builder.tuple(_key_of(builder, v("on")), builder.field(v("od"), "result"))
                ),
                builder.push(
                    v("rents"), expression_entry(builder.stage(builder.lower(v("on"))), builder.stage(dec_call))
                ),
                builder.increment(builder.field(v("oi"), "v")),
            ),
        ),
        # the result staged by res count, then the coroutine of that result type (none: no result, no row)
        builder.match_of(
            builder.field(v("r"), "res_count"),
            "__rc",
            None,
            ("none", finish(v("type_void"))),
            ("one", one),
            ("maybe_one", maybe_one),
            ("many", many),
        ),
    ]
    failed = _fail(builder, label, builder.concatenate(v("qname"), builder.string(": "), builder.join(v("r"), "; ")))
    per = [
        builder.let("qname", builder.field(v("qe"), "key")),
        builder.let("qin", builder.field(v("qe"), "value")),
        builder.match_of(builder.field(v("qin"), "query"), "r", None, ("ok", builder.sequence(*ok)), ("err", failed)),
    ]
    x.append(builder.let("entries", builder.list_new(entry_t)))
    x.append(builder.foreach(v("k_queries"), "qe", builder.sequence(*per)))
    return x, builder.call(
        builder.eval_builtin("expr_record"), builder.record(entry("loc", loc(builder)), entry("entries", v("entries")))
    )


def _version_key(builder, num):
    """Host expression: the constkey `v<num>` of the version number `num` (a host long): its variant's name."""
    return _key_of(builder, builder.concatenate(builder.string("v"), builder.to_string(num)))


def _version_lets(builder, versions):
    """Host statements binding `version` to the type of the enumeration of the versions `versions` (a host list of
    good_ormning_pg.atz's `migration_version` records): enum_llvm.atz's `type` over the constant tuple of the keys
    `v<N>` in the list's order (the keys staged into a tuple expression evaluated in the host's own context,
    `_host_lets`, the enumeration made the same way)."""
    v = builder.use
    tuple_ = builder.call(
        builder.eval_builtin("expr_tuple"), builder.record(entry("loc", loc(builder)), entry("elements", v("vkeys")))
    )
    made = builder.stage(
        builder.call(lower_times(builder, builder.field(v("enum"), "type"), 2), graft(builder, v("vtup")))
    )
    key = builder.stage(builder.lower(_version_key(builder, builder.field(v("vn"), "version"))))
    return [
        builder.let("vkeys", builder.list_new(builder.module_builder.types_expr())),
        builder.foreach(versions, "vn", builder.push(v("vkeys"), key)),
        builder.let("vtup", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), tuple_))),
        builder.let("vcv", module_must(builder, const_eval_in(builder, xx(builder), loc(builder), made))),
        *const_argument(
            builder, LABEL + ".versions", v("vcv"), ("record", [("type", "type")]), "ven", fail=fail_module(builder)
        ),
        builder.let("version", builder.field(v("ven"), "type")),
    ]


def _migration_ok(builder, label, res):
    """Host expression: the `migration` record of the `migration_res` host value `res`; a failed build throws the
    function's compile error with the build's messages."""
    failed = module_fail(
        builder,
        loc(builder),
        builder.concatenate(builder.string(label + ": the migration: "), builder.join(builder.use("mr"), "; ")),
    )
    return builder.match_of(res, "mr", None, ("ok", builder.use("mr")), ("err", failed))


def _versions_body(builder):
    """`versions(migration_res)` (a host function): its statements, returning the version enumeration's type."""
    v = builder.use
    x = _lets(builder)
    x.append(builder.let("k_migration", v("arg")))
    # the enumeration is made in the host's own context: a block of its own after the argument was read
    h = _host_lets(builder)
    h.append(builder.let("mg", _migration_ok(builder, LABEL + ".versions", v("k_migration"))))
    h += _version_lets(builder, builder.field(v("mg"), "versions"))
    x.append(
        builder.return_(
            builder.module_builder.labeled(
                "__h", builder.sequence(*h, builder.module_builder.return_to("__h", v("version")))
            )
        )
    )
    return x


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
    v = builder.use
    hxx = xx(builder)
    cp = v("cp")
    params = builder.field(cp, "parameters")
    fits = and_bool(
        builder,
        builder.equal(builder.field(params, "len"), builder.int_of(2)),
        and_bool(
            builder,
            is_equal(builder, hxx, builder.call_method(params, "get", builder.int_of(0)), v("version")),
            and_bool(
                builder,
                is_equal(builder, hxx, builder.call_method(params, "get", builder.int_of(1)), v("pg_conn_mut")),
                and_bool(
                    builder,
                    is_equal(builder, hxx, builder.field(cp, "ret"), v("type_void")),
                    opt_types_same(
                        builder,
                        hxx,
                        builder.field(cp, "throws"),
                        builder.option_some(builder.module_builder.eval_type(), v("error")),
                    ),
                ),
            ),
        ),
    )
    wanted = builder.concatenate(
        builder.string(" is not (version, connection) -> void throws the runtime's error, ("),
        type_description(builder, v("version")),
        builder.string(", "),
        type_description(builder, v("pg_conn_mut")),
        builder.string(") -> void throws "),
        type_description(builder, v("error")),
    )
    return builder.match_of(
        v("k_callback"),
        "cb",
        None,
        (
            "some",
            builder.sequence(
                builder.let(
                    "cp_o",
                    builder.call(
                        builder.field(v("lib"), "h_fn_parts"),
                        builder.record(entry("xx", hxx), entry("ty", builder.field(v("cb"), "ty"))),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(v("cp_o"), "is_some")),
                    fail(builder.string("the callback is not a coroutine (its `ty` is not a function type)")),
                ),
                builder.let("cp", builder.field(v("cp_o"), "value")),
                builder.if_only(
                    builder.not_(fits),
                    fail(
                        builder.concatenate(
                            builder.string("the callback's type "),
                            type_description(builder, builder.field(v("cb"), "ty")),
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
    g = _Gen(builder)
    k = g.k
    v = builder.use
    io = tasks.Io(builder, k)
    label = LABEL + ".migration"
    expr_t = builder.module_builder.types_expr()
    x = _lets(builder)
    x += [
        builder.let("k_rt", argument(builder, "rt")),
        builder.let("k_migration", argument(builder, "migration")),
        builder.let("k_callback", argument(builder, "callback")),
    ]
    x.append(builder.let("version", argument(builder, "version")))
    x += _rt_members(builder)
    # the rest in a block of its own: `arg` is the host's own context there (the type checks, the composed bodies)
    h = _host_lets(builder)

    def fail(msg):
        return module_fail(builder, loc(builder), builder.concatenate(builder.string(label + ": "), msg))

    def m(name):
        return builder.field(v("mg"), name)

    num = builder.field(v("mv"), "version")
    newer = k.less(v("ver"), k.number(builder.lower(num), "type_i64"))
    i64_enc = builder.lower(builder.field(builder.call_method(v("codecs"), "get", builder.string("i64")), "enc"))
    set_version = k.if_(
        newer,
        builder.let("__vt", g.owned_text("s_set")),
        builder.let("__vo", g.call("pg_oids_new", builder.tuple())),
        builder.call(builder.field(v("__vo"), "push"), k.number(20, "type_i32")),
        builder.let("__vc", g.call("pg_columns_new", builder.tuple())),
        builder.call(builder.field(v("__vc"), "push"), builder.call(i64_enc, k.number(builder.lower(num), "type_i64"))),
        builder.let("__vr", g.await_("run_call", v("c"), v("__vt"), v("__vo"), v("__vc"))),
    )
    # the callback awaited in place on the version's variant (the enumeration's constant at the version's index, as
    # its constructors make it: a constant integer in range) and the connection (lent for the await)
    variant = builder.module_builder.as_(builder.lower(builder.field(v("vi"), "v")), builder.lower(v("version")))
    callback_call = builder.call(builder.lower(builder.field(v("cb"), "call")), builder.tuple(variant, v("c")))
    latest = k.number(builder.lower(builder.field(v("latest"), "v")), "type_i64")
    h += [
        builder.let("mg", _migration_ok(builder, label, v("k_migration"))),
        _callback_check(builder, fail),
        *[
            _cstr(builder, "s_" + n, builder.string("gopu_m_" + n), m(n))
            for n in ["lock", "unlock", "get_version", "set_version"]
        ],
        builder.let("s_set", v("s_set_version")),
        builder.let("string_get", v("s_get_version")),
        # the init statements (both coroutines start with them)
        builder.let("inits", builder.list_new(expr_t)),
        builder.let("ii", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            m("init"),
            "is",
            builder.sequence(
                _cstr(
                    builder,
                    "cs",
                    builder.concatenate(builder.string("gopu_m_init_"), builder.to_string(builder.field(v("ii"), "v"))),
                    v("is"),
                ),
                builder.increment(builder.field(v("ii"), "v")),
                _push_stage(builder, "inits", builder.let("__it", g.owned_text("cs"))),
                _push_stage(builder, "inits", builder.let("__ir", g.exec_("__it"))),
            ),
        ),
        # the steps over the database's version `ver`: per newer version, its statements, the version set, the callback
        builder.let("steps", builder.list_new(expr_t)),
        builder.let(
            "latest",
            builder.record(
                entry("v", builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()))
            ),
        ),
        builder.let("vi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            m("versions"),
            "mv",
            builder.sequence(
                builder.module_builder.set(builder.field(v("latest"), "v"), num),
                builder.let("si", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    builder.field(v("mv"), "statements"),
                    "st",
                    builder.sequence(
                        _cstr(
                            builder,
                            "cs",
                            builder.concatenate(
                                builder.string("gopu_m_"),
                                builder.to_string(num),
                                builder.string("_"),
                                builder.to_string(builder.field(v("si"), "v")),
                            ),
                            v("st"),
                        ),
                        builder.increment(builder.field(v("si"), "v")),
                        _push_stage(
                            builder,
                            "steps",
                            k.if_(newer, builder.let("__st", g.owned_text("cs")), builder.let("__sr", g.exec_("__st"))),
                        ),
                    ),
                ),
                _push_stage(builder, "steps", set_version),
                builder.match_of(
                    v("k_callback"),
                    "cb",
                    None,
                    ("some", _push_stage(builder, "steps", k.if_(newer, callback_call))),
                    ("none", builder.sequence()),
                ),
                builder.increment(builder.field(v("vi"), "v")),
            ),
        ),
        _host_dep(
            builder,
            "steps_co",
            "coroutine_dependency",
            builder.string("gopu_migrate_steps"),
            _strs(builder, builder.string("c"), builder.string("ver")),
            _h_fn_t(builder, _types(builder, v("pg_conn_mut"), v("type_i64")), v("type_void")),
            _seq_expr(builder, "steps"),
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
                g.lo("error"),
                builder.sequence(
                    *g.run_text("s_rollback", "__mr"),
                    builder.call(
                        builder.lower(builder.field(v("lib"), "throw")),
                        builder.call_method_no_argument(v("__me"), "move"),
                    ),
                ),
            ),
            None,
        )

    lock_loop = k.loop(
        "lk",
        *g.run_text("s_begin", "__b"),
        builder.let("__l_t", g.owned_text("s_lock")),
        builder.let("__l", rolled_back(g.exec_("__l_t"))),
        k.if_(
            k.equal(builder.field(builder.field(v("__l"), "rows"), "len"), g.us(0)),
            *g.run_text("s_rollback", "__rb"),
            builder.let("__sl", io.executor_call("stream_loop", builder.field(v("c"), "stream"))),
            builder.let(
                "__w", io.await_operation(io.executor_call("sleep", v("__sl"), k.number(RETRY_MS, "type_u64")))
            ),
            k.continue_("lk"),
        ),
        rolled_back(
            builder.sequence(
                builder.let("__v", g.dec_i64("__l", "__l_t")),
                k.if_(k.greater(v("__v"), latest), g.throw("version", latest=latest, found=v("__v"))),
                builder.call(builder.lower(builder.field(v("steps_co"), "call")), builder.tuple(v("c"), v("__v"))),
                *g.run_text("s_unlock", "__u"),
                *g.run_text("s_commit", "__cm"),
                builder.sequence(),
            )
        ),
        k.break_("lk"),
    )
    none = g.call("i64_none", builder.tuple())
    get_version = builder.return_(
        builder.module_builder.labeled(
            "gv",
            builder.sequence(
                *g.run_text("string_get", "__g"),
                k.if_(
                    k.equal(builder.field(builder.field(v("__g"), "rows"), "len"), g.us(0)),
                    builder.module_builder.return_to("gv", none),
                ),
                builder.let("__gv", g.dec_i64("__g", "__g_t")),
                builder.module_builder.return_to(
                    "gv",
                    builder.if_else(k.equal(v("__gv"), k.number(-1, "type_i64")), none, g.call("i64_some", v("__gv"))),
                ),
            ),
        )
    )
    for name, last, ret in [
        ("migrate", lock_loop, v("type_void")),
        (
            "get_schema_version",
            get_version,
            builder.field(builder.call(builder.field(v("option"), "type"), v("type_i64")), "type"),
        ),
    ]:
        h += [
            builder.let("body_" + name, builder.list_new(expr_t)),
            builder.foreach(v("inits"), "ie", builder.push(v("body_" + name), v("ie"))),
            _push_stage(builder, "body_" + name, last),
            _host_dep(
                builder,
                name,
                "coroutine_dependency",
                builder.string("gopu_" + name),
                _strs(builder, builder.string("c")),
                _h_fn_t(builder, _types(builder, v("pg_conn_mut")), ret),
                _seq_expr(builder, "body_" + name),
            ),
        ]
    made = builder.record(entry("migrate", v("migrate")), entry("get_schema_version", v("get_schema_version")))
    x.append(
        builder.return_(
            builder.module_builder.labeled("__h", builder.sequence(*h, builder.module_builder.return_to("__h", made)))
        )
    )
    return x


def cf(builder, top, label, name, x, staged):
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
                entry("impl_body", builder.stage(body(builder, *x, result))),
                entry("exception_type", builder.option_type_some(errors_type(builder))),
                entry("description", builder.option_none(builder.module_builder.types_string())),
            ),
        )
    )


def module(builder):
    top = []
    _TG.imports(builder, top, libraries=("vec", "option", "union", "enum", "jiff"))
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("ex", builder.import_local("executor", "executor_uv.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("type_u8", builder.field(builder.use("lib"), "u8")))
    tasks.bind_text(builder, top)
    top.append(builder.let("gop", builder.import_local("gop", pg.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    x, members = _runtime_body(builder)
    cf(
        builder,
        top,
        LABEL + ".runtime",
        "dynamic",
        x,
        builder.stage(builder.lower(builder.record(*[entry(m_, builder.use(m_)) for m_ in members]))),
    )
    x, staged = _queries_body(builder)
    cf(builder, top, LABEL + ".queries", "queries", x, staged)
    # versions and migration: host functions over the application's values (the migration's build result; its
    # coroutine as an option of a coroutine record, `callback_t`)
    m_t = builder.field(builder.use("gop"), "migration_res", "type")
    set_function(
        builder,
        top,
        LABEL,
        "versions",
        m_t,
        builder.module_builder.eval_type(),
        builder.sequence(*_versions_body(builder)),
        exception_type=errors_type(builder),
    )
    co_t = co_record_t(builder)
    top.append(builder.let("callback_t", builder.module_builder.call(builder.module_builder.types_option(), co_t)))
    # `rt` as the host record a constant function's result is (`run`: a whole coroutine record, which the const_arg
    # spec reads a part of)
    rt_t = builder.record(
        *[entry(n, co_record_const_t(builder) if n == "run" else spec_type(builder, s_)) for n, s_ in RT_SPEC]
    )
    mig_arg_t = builder.record(
        entry("rt", rt_t),
        entry("migration", m_t),
        entry("version", builder.module_builder.eval_type()),
        entry("callback", builder.use("callback_t")),
    )
    mig_ret_t = builder.record(entry("migrate", co_t), entry("get_schema_version", co_t))
    set_function(
        builder,
        top,
        LABEL,
        "migration",
        mig_arg_t,
        mig_ret_t,
        builder.sequence(*_migration_body(builder)),
        exception_type=errors_type(builder),
    )
    top.append(builder.finish(builder.use("d")))
    exported = [entry(n, builder.field(builder.use(n + "_b"), "func")) for n in ["runtime", "queries"]]
    names = ["versions", "migration", "callback_t"]
    top.append(builder.return_(builder.record(*exported, *[entry(n, builder.use(n)) for n in names])))
    return top
