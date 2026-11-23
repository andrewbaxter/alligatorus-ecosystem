"""good-ormning-pg-uv.atz: the runtime of good-ormning's postgres code (the crate's generated `migrate`,
`get_schema_version` and query functions: good-ormning-0.8.1 src/pg/mod.rs, good-ormning-core's
src/pg/query/generate.rs), as llvm coroutines over the async client postgres-uv.atz. An application builds its
schema versions, migration and queries with good-ormning-pg.atz one stage up (a lowered block, where they are host
values) and turns them into constants with this module's host functions there; its constant functions then make the
coroutines, awaited from the application's coroutines (`.call(...)`) on the executor (executor-uv.atz).

Host functions (for the application's lowered block, the module imported there too):
- `query_spec(query_res)` -> `qspec`: a built query (good-ormning-pg.atz's `build_query` result) as a plain constant:
  its SQL, its parameters in first-appearance order (`$1`, ...) and outputs as codec names, the output names, the res
  count, whether the row is a record, the order of its function's arguments (first appearance), and the build's errors
  (a failed build: only those).
- `query_spec_ordered({query: query_res, order: list(str)})` -> `qspec`: the same, its function's arguments sorted
  by the position of their parameter names in `order`, the unlisted ones first (the crate's `arg_order` of
  `generate_query_functions`, which its query macros pass: the macro's parameter order); the statement's `$N` stay
  in first-appearance order.
- `migration_spec(migration_res)` -> `mspec`: a migration (good-ormning-pg.atz's `migrate` result: the init
  statements, the version get/set/lock/unlock statements, each version's number and statements) or its errors.

Constant functions:
- `runtime(pg)`, `pg` the application's postgres-uv.atz client record (`client(setup(()))`): the runtime `rt` the other
  functions take: the error union below (made once, so every coroutine made over the same `rt` throws the same type:
  `rt.error`), the codecs (an encoder and a decoder per type below) and the client parts they use.
- `queries({rt, queries: {<name>: qspec, ...}})` -> `{<name>: coroutine, ...}`: per query the coroutine
  `gopu_<name>(c, p0, ...)`: `c` the connection (`pg.conn_mut`), then the parameters by the types below, in the
  qspec's argument order. It sends the
  statement through `pg.query_params` (the extended protocol: every parameter with its type oid, binary; every result
  column binary) and returns by the res count: none: nothing; maybe_one: an option of the first row (more rows are
  ignored, as the crate's `res.first()`); one: the row (any other row count is `rows`); many: a vec of the rows. A row
  with one output and no `res_name` is that output's value, else a record by output name. A query whose build failed
  is the function's compile error (the build's messages). Two `queries` calls in one application must not share a
  query name (the coroutines' names are `gopu_<name>`).
- `migration({rt, migration: mspec, callbacks: {<version>: <coroutine>.call, ...}})` -> `{migrate,
  get_schema_version}`, coroutines over `c` (`pg.conn_mut`):
  - `migrate(c)`: the crate's algorithm: the init statements (creating `__good_version`), then a loop: `begin`; the
    lock statement (`update __good_version set lock = 1 where rid = 0 and lock = 0 returning version`); no row (another
    migration holds the lock): `rollback`, wait 100 ms (`ex.sleep`), again; a version past the latest is `version
    {latest, found}`; then each version newer than the database's: its statements, the version set (`$1` = its number,
    int8), its callback if it has one (on the same connection, inside the transaction); then the unlock statement and
    `commit`. A failure after `begin` sends `rollback`, then is rethrown (what tokio's `Transaction` drop does).
  - `get_schema_version(c)` -> option(i64): the init statements, then the version: none for no row or -1.
  The callbacks are keyed by version number (int keys: `{1: ...}`); a key the migration has no version for is a
  compile error. A callback is a CONSTANT coroutine wrapper over the connection alone (`(c)`, throwing `rt.error`; its
  result is dropped), such as the `.call` of a `queries` coroutine without parameters or of a `callback` coroutine:
  the application's own top-level coroutines (`coro_fn`, `coro_dep` in host code) are runtime values a constant
  function cannot take (nor are its own constant functions callable from its top level).
- `callback({rt, name, calls: (<coroutine>.call, ...)})` -> the coroutine `gopu_cb_<name>(c)`, awaiting each of
  `calls` (constant coroutine wrappers over the connection alone, throwing `rt.error`, such as parameterless `queries`
  coroutines) on `c` in order, their results dropped: a migration callback running several statements. `name` must be
  unique among an application's `callback` calls.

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
| utctime_s, utctime_ms, any_time | i64 ms since the epoch (UTC) | i64 ms (floor) | 1184 timestamptz | 1184 | 1185 |
| fixed_offset_time | `{ms: i64, offset: i32 minutes}` (sends the instant) | the same, offset 0 | 1184 | 1184 | 1185 |
A custom type is its base prim. `opt` is option(T) (a NULL is none; the parameter of an owned base, text or bytes, is
the option's `ref`), `arr` a vec(T) (borrowed: the vec's `ref`), `arr` of `opt` a vec(option(T)) (NULL elements);
arrays are one-dimensional (an empty one has no dimensions). Values are postgres' binary formats (big endian;
timestamptz = microseconds since 2000-01-01 UTC). good-ormning-pg.atz's `types` has no fixed_offset_time, so no
parameter or field has it; only a literal does, which postgres types as text: its column is an `oid` error (as the
crate's `DateTime<FixedOffset>` refuses a text column).

Errors: `rt.error`, a union thrown (an llvm exception) by every coroutine:
- `client {sql, error}`: the client's `error` (pg.error: io, protocol, auth, server) for the statement `sql` (an owned
  copy of its text);
- `version {latest, found}`: the database is at a version past the migration's latest;
- `null {sql, column}`: a NULL in a non-opt column (or a NULL element of a non-opt array);
- `length {sql, column}`: a fixed-size value of another byte length;
- `oid {sql, column, oid}`: a column (or an array's element type) of an oid the type doesn't accept;
- `range {sql, column}`: a u32 result outside 0..4294967295;
- `array {sql, column}`: a malformed array (not one dimension, a truncated header or element);
- `rows {sql, count}`: a `one` query returned `count` rows.

Ownership: owned parameters are borrowed for the call (`buf_ref`, option and vec `ref`s); results are owned by the
caller; the coroutines hold nothing past a call.

Not ported: the crate's generated Rust types (custom types are their base values; there are no newtypes), the
`res_name` struct names (a record is structural), jiff time types (the times are library-neutral ms), and
`tokio_postgres::GenericClient` (the connection is postgres-uv.atz's, a transaction is the statements on it).
"""

from ..core import values
from ..eco_mb import p
from ..llvm.kit import Kit, eq_any
from ..target_mb import (
    TargetLlvm,
    a,
    accessor,
    body,
    bound_type,
    const_arg,
    index_key,
    const_eval_in,
    conv,
    def_obj,
    err_cve,
    errs_t,
    loc,
    mk,
    ok_cve,
    ptr_at,
    ret_m,
    set_func,
    t,
    unwrap_cve_m,
    xx,
)
from ..uv import tasks
from . import pg

FILE = "good-ormning-pg-uv.atz"
LABEL = "good_ormning_pg_uv"
IMPORTS = ["lib", "vec", "option", "union", "lt", "ex", "ex_str_of", "values", "gop"]
_TG = TargetLlvm()

# the members of the postgres-uv client the runtime takes (`pg_<name>` in its body)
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
    ("query_params", ("rec", [("call", "wrapper")])),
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
    "time": ("t_i64", False, 1184, 1185, [1184], [1185]),
    "fixed": ("t_fixed", False, 1184, 1185, [1184], [1185]),
}
# fixed-size bases: their byte count
SIZES = {"i16": 2, "i32": 4, "i64": 8, "u32": 8, "f32": 4, "f64": 8, "bool": 1, "time": 8, "fixed": 8}
SHAPES = ["", "opt_", "arr_", "arr_opt_"]
CODEC_NAMES = [s + b for b in BASES for s in SHAPES]
CODEC_SPEC = ("rec", [("param", "type"), ("result", "type"), ("enc", "wrapper"), ("dec", "wrapper"), ("oid", "int")])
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
RES_COUNTS = ["none", "maybe_one", "one", "many"]
RT_SPEC = [
    *[("pg_" + n, s) for n, s in PG_SPEC],
    ("result_ref", "type"),
    ("error", "type"),
    *[("ek_" + k, "wrapper") for k in ERROR_KINDS],
    ("text_copy", "wrapper"),
    ("run", ("rec", [("call", "wrapper")])),
    ("i64_some", "wrapper"),
    ("i64_none", "wrapper"),
    *[(n, "wrapper") for n, _ in STATIC_SQL],
    ("codecs", ("map", CODEC_SPEC)),
]
PRIMS = ["i8", "u8", "i16", "i32", "i64", "u32", "u64", "f32", "f64", "i1", "usize", "void"]
QSPEC = [
    ("sql", "str"),
    ("params", "strs"),
    ("args", "strs"),
    ("outs", "strs"),
    ("names", "strs"),
    ("res", "str"),
    ("record", "bool"),
    ("errors", "strs"),
]
MSPEC = [
    ("init", "strs"),
    ("get_version", "str"),
    ("set_version", "str"),
    ("lock", "str"),
    ("unlock", "str"),
    ("numbers", "longs"),
    ("statements", "strss"),
    ("errors", "strs"),
]
# 2000-01-01 (postgres' timestamp epoch) in ms since 1970-01-01
PG_EPOCH_MS = 946684800000
# the migration lock's retry wait (the crate's)
RETRY_MS = 100


class _Gen:
    """Staged code in the const functions' bodies (`Kit` depth 1: the bodies' host locals are lowered in)."""

    def __init__(self, e):
        self.e = e
        self.k = Kit(e, 1)

    def lo(self, name):
        return self.e.lower(self.e.v(name))

    def call(self, name, *args):
        e = self.e
        return e.call(self.lo(name), args[0] if len(args) == 1 else e.tup(*args))

    def await_(self, co, *args):
        """The coroutine `co` (the host local of its `call`) awaited in place."""
        e = self.e
        return e.call(self.lo(co), args[0] if len(args) == 1 else e.tup(*args))

    def exec_(self, text):
        """A statement without parameters (the owned byte vec binding `text`) run on `c`: its result."""
        e = self.e
        return e.mb.labeled(
            "__x",
            e.seq(
                # the (empty) type and parameter vecs, bound: the call borrows them
                e.let("__xo", self.call("pg_oids_new", e.tup())),
                e.let("__xc", self.call("pg_columns_new", e.tup())),
                e.mb.return_to("__x", self.await_("run_call", e.v("c"), e.v(text), e.v("__xo"), e.v("__xc"))),
            ),
        )

    def us(self, n):
        return self.k.num(n, "t_usize")

    def throw(self, kind, **fields):
        e = self.e
        return e.call(
            e.lower(e.fld(e.v("lib"), "throw")),
            e.call(self.lo("ek_" + kind), e.rec(*[p(k_, v) for k_, v in fields.items()])),
        )

    def throw_at(self, kind, **fields):
        """A decoding failure of the column `j` of the query `sql` (both bindings)."""
        e = self.e
        return self.throw(kind, sql=self.call("text_copy", e.v("sql")), column=e.v("j"), **fields)

    def owned_text(self, cs):
        """A new owned byte vec of the text dependency host local `cs`."""
        e = self.e
        k = self.k
        return e.mb.labeled(
            "__tb",
            e.seq(
                e.let("__tb_b", self.call("pg_buf_new", e.tup())),
                e.call(e.fld(e.v("__tb_b"), "extend"), e.mb.as_(e.tup(k.cstr(cs), k.clen(cs)), self.lo("ex_str_of"))),
                e.mb.return_to("__tb", e.call_m0(e.v("__tb_b"), "move")),
            ),
        )

    def run_text(self, cs, bind):
        """Statements (a list): the text dependency host local `cs` run on `c`, its result bound as `bind`."""
        e = self.e
        return [e.let(bind + "_t", self.owned_text(cs)), e.let(bind, self.exec_(bind + "_t"))]

    def be(self, b, at, n):
        """The `n` bytes of the byte vec `b` from `at` as a big endian u64."""
        return self.call("be_get", b, at, n)

    def put(self, b, x, n):
        """Statement: the low `n` bytes of the u64 `x` pushed onto `b`, big endian."""
        return self.call("be_put", b, x, self.us(n))

    def any_eq(self, x, values_):
        k = self.k
        return eq_any(self.e, x, [k.num(v, "t_i32") for v in values_], k.or_)

    def dec_i64(self, r, sql):
        """Column 0 of row 0 of the result binding `r` (the statement `sql`) as an i64."""
        e = self.e
        f = e.lower(e.fld(e.call_m(e.v("codecs"), "get", e.s("i64")), "dec"))
        return e.call(f, e.tup(e.v(r), self.us(0), self.us(0), e.v(sql)))


def _fn_t(e, params, ret):
    return e.call(
        e.fld(e.v("lib"), "fn_throws"),
        e.rec(p("params", e.tup(*[e.v(t_) for t_ in params])), p("ret", e.v(ret)), p("throws", e.v("error"))),
    )


def _dep(e, x, name, params, ret, body_, coro=False):
    """A dependency of the runtime (a function, labeled `fn`; or a coroutine): `params` (name, type binding) pairs."""
    x.append(
        e.let(
            name,
            e.call(
                e.fld(e.v("lib"), "coro_dep" if coro else "func_dep"),
                e.rec(
                    p("name", e.s("gopu_" + name)),
                    p("params", e.tup(*[e.s(n) for n, _ in params])),
                    p("ty", _fn_t(e, [t_ for _, t_ in params], ret)),
                    p("body", e.stage(body_ if coro else e.mb.labeled("fn", body_))),
                ),
            ),
        )
    )


def _scratch(g, uint):
    """Statements binding `__sm`, a zeroed stack block a float's bits go through, and `__sp`, its address as a pointer
    to the unsigned integer `uint`; and the pointer as one to a type named by its suffix (`f32`, `f64`)."""
    e = g.e
    lets = [
        e.let("__sm", e.call(e.lower(e.fld(e.v("values"), "zero")), g.lo("t_scratch"))),
        e.let(
            "__sp",
            e.call(e.lower(e.fld(e.v("lib"), "addr_of")), e.rec(p("value", e.v("__sm")), p("to", g.lo("t_p" + uint)))),
        ),
    ]
    return lets, lambda t_: conv(e, g.lo("ptr_cast"), e.v("__sp"), g.lo("t_p" + t_))


def _put_body(g, base):
    """The body of `put_<base>(o, x)`: the binary form of `x` pushed onto the byte vec `o`."""
    e = g.e
    k = g.k
    v = e.v
    if base in ("text", "bytes"):
        return e.call(e.fld(v("o"), "extend"), e.call(e.fld(v("x"), "slice"), e.tup()))
    if base == "bool":
        return e.call(e.fld(v("o"), "push"), e.if_else(v("x"), k.num(1, "t_u8"), k.num(0, "t_u8")))
    if base == "time":
        us_ = k.mul(k.sub(v("x"), k.num(PG_EPOCH_MS, "t_i64")), k.num(1000, "t_i64"))
        return g.put(v("o"), k.wrap(us_, "t_u64"), 8)
    if base == "fixed":
        return g.call("put_time", v("o"), e.fld(v("x"), "ms"))
    if base in ("f32", "f64"):
        uint = "u32" if base == "f32" else "u64"
        lets, as_ = _scratch(g, uint)
        return e.seq(
            *lets,
            e.mb.set(ptr_at(e, as_(base), e.n(0)), v("x")),
            e.let("__bits", ptr_at(e, v("__sp"), e.n(0))),
            g.put(v("o"), k.wrap(e.mb.as_(v("__bits"), g.lo("t_" + uint)), "t_u64"), SIZES[base]),
        )
    return g.put(v("o"), k.wrap(v("x"), "t_u64"), SIZES[base])


def _get_body(g, base):
    """The body of `get_<base>(b, at, n, sql, j)`: the value of the `n` bytes of `b` from `at` (column `j`)."""
    e = g.e
    k = g.k
    v = e.v
    out = []
    if base in SIZES:
        out.append(k.if_(k.ne(v("n"), g.us(SIZES[base])), g.throw_at("length")))
    raw = g.be(v("b"), v("at"), v("n"))
    i64 = lambda n: k.num(n, "t_i64")  # noqa: E731
    if base in ("text", "bytes"):
        sub = e.call(e.fld(e.call(e.fld(v("b"), "slice"), e.tup()), "sub"), e.tup(v("at"), k.add(v("at"), v("n"))))
        out += [
            e.let("o", g.call("pg_buf_new", e.tup())),
            e.call(e.fld(v("o"), "extend"), sub),
            k.ret(e.call_m0(v("o"), "move")),
        ]
    elif base == "bool":
        out.append(k.ret(k.ne(e.call(e.fld(v("b"), "at"), v("at")), k.num(0, "t_u8"))))
    elif base == "u32":
        out += [
            e.let("w", k.wrap(raw, "t_i64")),
            k.if_(k.or_(k.lt(v("w"), i64(0)), k.gt(v("w"), i64(4294967295))), g.throw_at("range")),
            k.ret(k.wrap(v("w"), "t_u32")),
        ]
    elif base == "time":
        out += [
            e.let("w", k.wrap(raw, "t_i64")),
            e.let("q", k.div(v("w"), i64(1000))),
            k.if_(k.lt(k.rem(v("w"), i64(1000)), i64(0)), k.set(v("q"), k.sub(v("q"), i64(1)))),
            k.ret(k.add(v("q"), i64(PG_EPOCH_MS))),
        ]
    elif base == "fixed":
        ms = g.call("get_time", v("b"), v("at"), v("n"), v("sql"), v("j"))
        out.append(k.ret(e.mb.as_(e.rec(p("ms", ms), p("offset", k.num(0, "t_i32"))), g.lo("t_fixed"))))
    elif base in ("f32", "f64"):
        uint = "u32" if base == "f32" else "u64"
        lets, as_ = _scratch(g, uint)
        out += [
            *lets,
            e.mb.set(ptr_at(e, v("__sp"), e.n(0)), k.wrap(raw, "t_" + uint)),
            e.let("__f", ptr_at(e, as_(base), e.n(0))),
            k.ret(e.mb.as_(v("__f"), g.lo("t_" + base))),
        ]
    else:
        out.append(k.ret(k.wrap(raw, BASES[base][0])))
    return e.seq(*out)


def _elem_put(g, base, b, x):
    """Statements: the array element `x` (its length, then its bytes) pushed onto `b`."""
    e = g.e
    return [
        e.let("__et", g.call("pg_buf_new", e.tup())),
        g.call("put_" + base, e.v("__et"), x),
        g.put(b, g.k.wrap(e.fld(e.v("__et"), "len"), "t_u64"), 4),
        e.call(e.fld(b, "extend"), e.call(e.fld(e.v("__et"), "slice"), e.tup())),
    ]


def _enc_body(g, shape, base):
    """The body of `enc_<shape><base>(x)`: the parameter `x` as a `Column`."""
    e = g.e
    k = g.k
    v = e.v
    b = v("b")
    new_b = e.let("b", g.call("pg_buf_new", e.tup()))
    done = k.ret(g.call("pg_column_value", e.call_m0(b, "move")))
    if shape == "":
        return e.seq(new_b, g.call("put_" + base, b, v("x")), done)
    if shape == "opt_":
        return e.match_of(
            v("x"),
            "xv",
            None,
            ("none", k.ret(g.call("pg_column_null", e.tup()))),
            ("some", e.seq(new_b, g.call("put_" + base, b, v("xv")), done)),
        )
    elem = e.call(e.fld(v("x"), "at"), v("i"))
    if shape == "arr_":
        put_elem = e.seq(*_elem_put(g, base, b, elem))
    else:
        put_elem = e.match_of(
            elem,
            "ev",
            None,
            ("none", g.put(b, k.num(4294967295, "t_u64"), 4)),
            ("some", e.seq(*_elem_put(g, base, b, v("ev")))),
        )
    u64 = lambda n: k.num(n, "t_u64")  # noqa: E731
    eoid = u64(BASES[base][2])
    return e.seq(
        new_b,
        e.let("n", e.fld(v("x"), "len")),
        # an empty array: no dimensions
        k.if_(k.eq(v("n"), g.us(0)), g.put(b, u64(0), 4), g.put(b, u64(0), 4), g.put(b, eoid, 4), done),
        # one dimension (the has-null flag 0: the server derives it), its size and lower bound 1, the elements
        *[g.put(b, x_, 4) for x_ in [u64(1), u64(0), eoid, k.wrap(v("n"), "t_u64"), u64(1)]],
        e.let("i", g.us(0)),
        k.loop("l", k.if_(k.eq(v("i"), v("n")), k.brk("l")), put_elem, k.set(v("i"), k.add(v("i"), g.us(1)))),
        done,
    )


def _dec_array(g, shape, base, get):
    """The decoding of an array column (`cv`, its bytes) into a vec."""
    e = g.e
    k = g.k
    v = e.v
    bl = v("bl")
    i32 = lambda n: k.num(n, "t_i32")  # noqa: E731
    i32_at = lambda at: k.wrap(g.be(v("cv"), at, g.us(4)), "t_i32")  # noqa: E731
    if shape == "arr_opt_":
        some = lambda x_: g.call("o_" + base + "_some", x_)  # noqa: E731
        elem_null = e.call(e.fld(v("out"), "push"), g.call("o_" + base + "_none", e.tup()))
    else:
        some = lambda x_: x_  # noqa: E731
        elem_null = g.throw_at("null")
    return e.seq(
        e.let("bl", e.fld(v("cv"), "len")),
        k.if_(k.lt(bl, g.us(12)), g.throw_at("array")),
        e.let("nd", i32_at(g.us(0))),
        e.let("eo", i32_at(g.us(8))),
        e.let("out", g.call(("vo_" if shape == "arr_opt_" else "v_") + base + "_new", e.tup())),
        k.if_(k.eq(v("nd"), i32(0)), k.ret(e.call_m0(v("out"), "move"))),
        k.if_(k.or_(k.ne(v("nd"), i32(1)), k.lt(bl, g.us(20))), g.throw_at("array")),
        k.if_(e.not_(g.any_eq(v("eo"), BASES[base][4])), g.throw_at("oid", oid=v("eo"))),
        e.let("cnt", i32_at(g.us(12))),
        k.if_(k.lt(v("cnt"), i32(0)), g.throw_at("array")),
        e.let("n", k.wrap(v("cnt"), "t_usize")),
        e.let("pos", g.us(20)),
        e.let("ei", g.us(0)),
        k.loop(
            "l",
            k.if_(k.eq(v("ei"), v("n")), k.brk("l")),
            k.if_(k.gt(k.add(v("pos"), g.us(4)), bl), g.throw_at("array")),
            e.let("el", i32_at(v("pos"))),
            k.set(v("pos"), k.add(v("pos"), g.us(4))),
            k.if_else(
                k.eq(v("el"), i32(-1)),
                elem_null,
                e.seq(
                    k.if_(k.lt(v("el"), i32(0)), g.throw_at("array")),
                    e.let("ln", k.wrap(v("el"), "t_usize")),
                    k.if_(k.gt(k.add(v("pos"), v("ln")), bl), g.throw_at("array")),
                    e.call(e.fld(v("out"), "push"), some(get(v("pos"), v("ln")))),
                    k.set(v("pos"), k.add(v("pos"), v("ln"))),
                ),
            ),
            k.set(v("ei"), k.add(v("ei"), g.us(1))),
        ),
        k.ret(e.call_m0(v("out"), "move")),
    )


def _dec_body(g, shape, base):
    """The body of `dec_<shape><base>(r, i, j, sql)`: column `j` of row `i` of the result `r` (of the query `sql`)."""
    e = g.e
    k = g.k
    v = e.v
    get = lambda at, n: g.call("get_" + base, v("cv"), at, n, v("sql"), v("j"))  # noqa: E731
    accept = BASES[base][5] if shape.startswith("arr") else BASES[base][4]
    column = e.call(e.fld(e.fld(e.call(e.fld(e.fld(v("r"), "rows"), "at"), v("i")), "columns"), "at"), v("j"))
    null = k.ret(g.call("o_" + base + "_none", e.tup())) if shape == "opt_" else g.throw_at("null")
    whole = get(g.us(0), e.fld(v("cv"), "len"))
    value = {
        "": lambda: k.ret(whole),
        "opt_": lambda: k.ret(g.call("o_" + base + "_some", whole)),
        "arr_": lambda: _dec_array(g, shape, base, get),
        "arr_opt_": lambda: _dec_array(g, shape, base, get),
    }[shape]()
    return e.seq(
        e.let("ft", e.fld(e.call(e.fld(e.fld(v("r"), "fields"), "at"), v("j")), "type_oid")),
        k.if_(e.not_(g.any_eq(v("ft"), accept)), g.throw_at("oid", oid=v("ft"))),
        e.match_of(column, "cv", None, ("null", null), ("value", value)),
    )


def _lib_t(e, bind, factory, arg):
    return e.let(bind, e.call(e.fld(e.v("lib"), factory), arg))


def _runtime_body(e):
    """`runtime(pg)`: the host statements and the names of the record it yields."""
    g = _Gen(e)
    k = g.k
    v = e.v
    x = [e.let(n, e.lower(e.v(n))) for n in IMPORTS]
    x += const_arg(e, LABEL + ".runtime", a(e, "argument"), ("rec", PG_SPEC), "pg", "pg")
    for n, _ in PG_SPEC:
        x.append(e.let("pg_" + n, e.fld(v("pg"), n)))
    x.append(e.let("pg_query_params_call", e.fld(v("pg_query_params"), "call")))
    for n in PRIMS:
        x.append(e.let("t_" + n, e.fld(v("lib"), n)))
    for n in ["u32", "u64", "f32", "f64"]:
        x.append(_lib_t(e, "t_p" + n, "ptr", v("t_" + n)))
    x.append(e.let("ptr_cast", e.fld(v("lib"), "ptr_cast")))
    w_field = e.call(e.fld(v("lib"), "field"), e.rec(p("key", e.s("w")), p("ty", v("t_i64"))))
    x.append(_lib_t(e, "t_scratch", "struct", e.rec(p("name", e.s("gopu.scratch")), p("fields", e.tup(w_field)))))
    x.append(_lib_t(e, "t_fixed", "record", e.rec(p("ms", v("t_i64")), p("offset", v("t_i32")))))
    x.append(
        e.let(
            "result_ref",
            e.call(e.fld(v("lt"), "ref"), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", v("pg_result")))),
        )
    )
    # the error
    x.append(e.let("ek_d", e.call(e.fld(v("union"), "declare"), e.tup(*[e.s(k_) for k_ in ERROR_KINDS]))))
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(_lib_t(e, "ekp_" + kind, "record", e.rec(*[p(n, v(t_)) for n, t_ in fields])))
        payloads.append(p(kind, v("ekp_" + kind)))
    union_impl = e.rec(p("union", e.fld(v("ek_d"), "raw")), p("payloads", e.rec(*payloads)))
    x.append(e.let("ek_i", e.call(e.fld(v("union"), "impl"), union_impl)))
    x.append(e.let("error", e.fld(v("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(e.let("ek_" + kind, e.call(e.fld(e.fld(v("ek_i"), "make"), "get"), e.s(kind))))
    for name, text in STATIC_SQL:
        x.append(_cstr(e, name, e.s("gopu_" + name), e.s(text)))
    # the types of each base: its value, parameter, option and vecs
    for base, (vt, owned, *_r) in BASES.items():
        x.append(e.let("tv_" + base, v(vt)))
        x.append(e.let("tp_" + base, v("pg_buf_ref") if owned else v(vt)))
        x.append(e.let("o_" + base, e.call(e.fld(v("option"), "type"), v(vt))))
        x.append(e.let("v_" + base, e.call(e.fld(v("vec"), "type"), v(vt))))
        x.append(e.let("vo_" + base, e.call(e.fld(v("vec"), "type"), e.fld(v("o_" + base), "type"))))
        for part in ["type", "ref", "some", "none"]:
            x.append(e.let(f"o_{base}_{part}", e.fld(v("o_" + base), part)))
        for vn in ["v_", "vo_"]:
            for part in ["type", "ref", "new"]:
                x.append(e.let(f"{vn}{base}_{part}", e.fld(v(vn + base), part)))
    x.append(e.let("i64_some", v("o_i64_some")))
    x.append(e.let("i64_none", v("o_i64_none")))
    copied = e.call(e.fld(v("o"), "extend"), e.call(e.fld(v("s"), "slice"), e.tup()))
    new_o = e.let("o", g.call("pg_buf_new", e.tup()))
    _dep(e, x, "text_copy", [("s", "pg_buf_ref")], "pg_buf", e.seq(new_o, copied, k.ret(e.call_m0(v("o"), "move"))))
    step = k.set(v("i"), k.add(v("i"), g.us(1)))
    byte = k.wrap(e.call(e.fld(v("b"), "at"), k.add(v("at"), v("i"))), "t_u64")
    _dep(
        e,
        x,
        "be_get",
        [("b", "pg_buf_ref"), ("at", "t_usize"), ("n", "t_usize")],
        "t_u64",
        e.seq(
            e.let("r", k.num(0, "t_u64")),
            e.let("i", g.us(0)),
            k.loop(
                "l",
                k.if_(k.eq(v("i"), v("n")), k.brk("l")),
                k.set(v("r"), k.or_(k.shl(v("r"), k.num(8, "t_u64")), byte)),
                step,
            ),
            k.ret(v("r")),
        ),
    )
    _dep(
        e,
        x,
        "be_put",
        [("b", "pg_buf_mut"), ("x", "t_u64"), ("n", "t_usize")],
        "t_void",
        e.seq(
            e.let("i", g.us(0)),
            k.loop(
                "l",
                k.if_(k.eq(v("i"), v("n")), k.brk("l")),
                e.let("sh", k.wrap(k.mul(k.sub(k.sub(v("n"), v("i")), g.us(1)), g.us(8)), "t_u64")),
                e.call(e.fld(v("b"), "push"), k.wrap(k.ushr(v("x"), v("sh")), "t_u8")),
                step,
            ),
        ),
    )
    # run((c, sql, oids, cols)): one statement through the extended protocol, a client failure thrown as `client`
    caught = g.throw("client", sql=g.call("text_copy", v("sql")), error=e.call_m0(v("__pe"), "move"))
    _dep(
        e,
        x,
        "run",
        [("c", "pg_conn_mut"), ("sql", "pg_buf_ref"), ("oids", "pg_oids_ref"), ("cols", "pg_columns_ref")],
        "pg_result",
        e.seq(
            e.mb.try_catch_finally(
                e.ret(g.await_("pg_query_params_call", v("c"), v("sql"), v("oids"), v("cols"))),
                ("__pe", g.lo("pg_error"), caught),
                None,
            ),
        ),
        coro=True,
    )
    codecs = []
    for base in BASES:
        _dep(e, x, "put_" + base, [("o", "pg_buf_mut"), ("x", "tp_" + base)], "t_void", _put_body(g, base))
        get_params = [("b", "pg_buf_ref"), ("at", "t_usize"), ("n", "t_usize"), ("sql", "pg_buf_ref"), ("j", "t_usize")]
        _dep(e, x, "get_" + base, get_params, "tv_" + base, _get_body(g, base))
        owned = BASES[base][1]
        for shape in SHAPES:
            cn = shape + base
            param, result = {
                "": ("tp_" + base, "tv_" + base),
                "opt_": (f"o_{base}_ref" if owned else f"o_{base}_type", f"o_{base}_type"),
                "arr_": (f"v_{base}_ref", f"v_{base}_type"),
                "arr_opt_": (f"vo_{base}_ref", f"vo_{base}_type"),
            }[shape]
            _dep(e, x, "enc_" + cn, [("x", param)], "pg_t_Column", _enc_body(g, shape, base))
            dec_params = [("r", "result_ref"), ("i", "t_usize"), ("j", "t_usize"), ("sql", "pg_buf_ref")]
            _dep(e, x, "dec_" + cn, dec_params, result, _dec_body(g, shape, base))
            oid = BASES[base][3] if shape.startswith("arr") else BASES[base][2]
            fields = [("param", v(param)), ("result", v(result)), ("enc", v("enc_" + cn)), ("dec", v("dec_" + cn))]
            codecs.append(p(cn, e.rec(*fields, p("oid", e.int_of(oid)))))
    x.append(e.let("codecs", e.rec(*codecs)))
    return x, [n for n, _ in RT_SPEC]


def _rt_lets(e, label, extra):
    """The start of `queries`/`migration`: the imports lowered in, the argument `{rt, <extra>...}` read (`k`), the
    runtime's members bound by name (`codecs`: the host map of codecs by name)."""
    v = e.v
    x = [e.let(n, e.lower(e.v(n))) for n in IMPORTS]
    x += const_arg(e, label, a(e, "argument"), ("rec", [("rt", ("rec", RT_SPEC)), *extra]), "k", "argument")
    for n, _ in RT_SPEC:
        x.append(e.let(n, e.fld(v("k_rt"), n)))
    x.append(e.let("run_call", e.fld(v("run"), "call")))
    for n in PRIMS:
        x.append(e.let("t_" + n, e.fld(v("lib"), n)))
    # tasks.Io's awaits name the target `llvm`
    x.append(e.let("llvm", v("lib")))
    return x


def _push_stage(e, lst, expr):
    return e.push(e.v(lst), e.stage(expr))


def _key_of(e, s):
    return e.mb.as_(s, e.mb.types_constkey())


def _cstr(e, bind, name, text):
    """Host statement: the text dependency `bind` (`name`, `text` host strings)."""
    return e.let(bind, e.call(e.fld(e.v("lib"), "cstr_dep"), e.rec(p("name", name), p("text", text))))


def _h_fn_t(e, params, ret):
    """Host expression: the throwing function type over the host list of parameter types `params`."""
    v = e.v
    return e.call(e.fld(v("lib"), "h_fn_throws"), e.rec(p("params", params), p("ret", ret), p("throws", v("error"))))


def _seq_expr(e, stmts):
    """Host expression: the staged sequence of the host list of staged statements `stmts`."""
    return e.call(
        e.eval_builtin("expr_seq"), e.rec(p("loc", loc(e)), p("exprs", e.v(stmts)), p("return_stop", e.b(True)))
    )


def _host_dep(e, bind, factory, name, params, ty_, body_):
    """Host statement: the dependency `bind` made by the llvm module's `factory` (host values throughout)."""
    fields = e.rec(p("name", name), p("params", params), p("ty", ty_), p("body", body_))
    return e.let(bind, e.call(e.fld(e.v("lib"), factory), fields))


def _strs(e, *items):
    return e.list_new(e.mb.types_string(), *items)


def _types(e, *items):
    return e.list_new(e.mb.eval_type(), *items)


def _fail(e, label, msg):
    return ret_m(e, err_cve(e, loc(e), e.cat(e.s(label + ": "), msg)))


def _fail_errors(e, label, what, errors):
    """Host statement: the const function's error when the spec's `errors` (a host list) are not empty."""
    return e.if_only(
        e.not_(e.eq(e.fld(errors, "len"), e.int_of(0))), _fail(e, label, e.cat(what, e.s(": "), e.join(errors, "; ")))
    )


def _queries_body(e):
    """`queries({rt, queries})`: the host statements and the staged record of the coroutines."""
    g = _Gen(e)
    k = g.k
    v = e.v
    label = LABEL + ".queries"
    expr_t = e.mb.types_expr()
    entry_t = e.mb.builtin("types", "expr_record_entry")
    x = _rt_lets(e, label, [("queries", ("map", ("obj", e.lower(e.fld(v("qspec"), "type")))))])

    def stage_push(expr):
        return _push_stage(e, "stmts", expr)

    def codec(ck):
        return e.call_m(v("codecs"), "get", ck)

    def res_is(name):
        return e.eq(e.call_m0(v("qo"), "res"), e.dstr(name))

    def entry(key, value):
        return e.call(e.eval_builtin("expr_record_entry"), e.rec(p("key", key), p("value", value)))

    def finish(ret_t):
        """The query's coroutine `gopu_<name>` (params, the staged statements, result `ret_t`) as its entry."""
        return e.seq(
            _host_dep(
                e,
                "co",
                "coro_dep",
                e.cat(e.s("gopu_"), v("qname")),
                v("pnames"),
                _h_fn_t(e, v("ptypes"), ret_t),
                _seq_expr(e, "stmts"),
            ),
            e.push(v("entries"), entry(e.stage(e.lower(v("qname"))), e.stage(e.lower(v("co"))))),
        )

    sql = v("__sql")
    rows_len = e.fld(e.fld(v("__r"), "rows"), "len")
    row_of = lambda i: g.call("row_make", v("__r"), i, sql)  # noqa: E731
    col_index = k.num(e.lower(e.fld(v("oi"), "v")), "t_usize")
    dec_call = e.call(e.lower(e.fld(v("od"), "dec")), e.tup(v("r"), v("i"), col_index, v("sql")))
    param_use = e.mb.scope_use_key(e.lower(_key_of(e, v("pn"))))
    per = [
        e.let("qname", e.fld(v("qe"), "key")),
        e.let("qo", e.fld(v("qe"), "value")),
        _fail_errors(e, label, v("qname"), e.call_m0(v("qo"), "errors")),
        _cstr(e, "cs", e.cat(e.s("gopu_q_"), v("qname")), e.call_m0(v("qo"), "sql")),
        e.let("ptypes", _types(e, v("pg_conn_mut"))),
        e.let("pnames", _strs(e, e.s("c"))),
        e.let("stmts", e.list_new(expr_t)),
        e.let("pi", e.rec(p("v", e.int_of(0)))),
        stage_push(e.let("__sql", g.owned_text("cs"))),
        stage_push(e.let("__oids", g.call("pg_oids_new", e.tup()))),
        stage_push(e.let("__cols", g.call("pg_columns_new", e.tup()))),
        # the statement's parameters `p0`.. ($1..): each its type oid and its binary value; the coroutine's
        # parameters are in the function's argument order (`args`)
        e.let("pts", e.map_new(e.mb.types_string(), e.mb.eval_type())),
        e.foreach(
            e.call_m0(v("qo"), "params"),
            "ar",
            e.seq(
                e.let("cd", codec(v("ar"))),
                e.let("pn", e.cat(e.s("p"), e.to_str(e.fld(v("pi"), "v")))),
                e.incr(e.fld(v("pi"), "v")),
                e.call_m(v("pts"), "put", e.tup(v("pn"), e.fld(v("cd"), "param"))),
                stage_push(e.call(e.fld(v("__oids"), "push"), e.mb.as_(e.lower(e.fld(v("cd"), "oid")), g.lo("t_i32")))),
                stage_push(e.call(e.fld(v("__cols"), "push"), e.call(e.lower(e.fld(v("cd"), "enc")), param_use))),
            ),
        ),
        e.foreach(
            e.call_m0(v("qo"), "args"),
            "an",
            e.seq(e.push(v("pnames"), v("an")), e.push(v("ptypes"), e.call_m(v("pts"), "get", v("an")))),
        ),
        stage_push(e.let("__r", g.await_("run_call", v("c"), sql, v("__oids"), v("__cols")))),
        # the row: one output is the value itself, else a record by output name (`row_make(r, i, sql)`)
        e.let("rm", e.map_new(e.mb.types_constkey(), e.mb.eval_type())),
        e.let("rents", e.list_new(entry_t)),
        e.let("oi", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            e.call_m0(v("qo"), "outs"),
            "oc",
            e.seq(
                e.let("od", codec(v("oc"))),
                e.let("on", e.call_m(e.call_m0(v("qo"), "names"), "get", e.fld(v("oi"), "v"))),
                e.call_m(v("rm"), "put", e.tup(_key_of(e, v("on")), e.fld(v("od"), "result"))),
                e.push(v("rents"), entry(e.stage(e.lower(v("on"))), e.stage(dec_call))),
                e.incr(e.fld(v("oi"), "v")),
            ),
        ),
        # the result staged by res count, then the coroutine of that result type (none: no result, no row)
        e.if_only(res_is("none"), finish(v("t_void"))),
        e.if_only(
            e.not_(res_is("none")),
            e.seq(
                e.let(
                    "row_t",
                    e.if_else(
                        e.call_m0(v("qo"), "record"),
                        e.call(e.fld(v("lib"), "h_record"), v("rm")),
                        e.fld(codec(e.call_m(e.call_m0(v("qo"), "outs"), "get", e.int_of(0))), "result"),
                    ),
                ),
                e.let(
                    "row_body",
                    e.if_else(
                        e.call_m0(v("qo"), "record"),
                        e.call(e.eval_builtin("expr_record"), e.rec(p("loc", loc(e)), p("entries", v("rents")))),
                        e.fld(e.call_m(v("rents"), "get", e.int_of(0)), "value"),
                    ),
                ),
                _host_dep(
                    e,
                    "row_make",
                    "func_dep",
                    e.cat(e.s("gopu_row_"), v("qname")),
                    _strs(e, e.s("r"), e.s("i"), e.s("sql")),
                    _h_fn_t(e, _types(e, v("result_ref"), v("t_usize"), v("pg_buf_ref")), v("row_t")),
                    v("row_body"),
                ),
                e.if_only(
                    res_is("one"),
                    e.seq(
                        stage_push(
                            k.if_(
                                k.ne(rows_len, g.us(1)), g.throw("rows", sql=g.call("text_copy", sql), count=rows_len)
                            )
                        ),
                        stage_push(e.ret(row_of(g.us(0)))),
                        finish(v("row_t")),
                    ),
                ),
                e.if_only(
                    res_is("maybe_one"),
                    e.seq(
                        e.let("ro", e.call(e.fld(v("option"), "type"), v("row_t"))),
                        stage_push(
                            e.ret(
                                e.if_else(
                                    k.eq(rows_len, g.us(0)),
                                    e.call(e.lower(e.fld(v("ro"), "none")), e.tup()),
                                    e.call(e.lower(e.fld(v("ro"), "some")), row_of(g.us(0))),
                                )
                            )
                        ),
                        finish(e.fld(v("ro"), "type")),
                    ),
                ),
                e.if_only(
                    res_is("many"),
                    e.seq(
                        e.let("rv", e.call(e.fld(v("vec"), "type"), v("row_t"))),
                        stage_push(e.let("__o", e.call(e.lower(e.fld(v("rv"), "new")), e.tup()))),
                        stage_push(e.let("__i", g.us(0))),
                        stage_push(
                            k.loop(
                                "rl",
                                k.if_(k.eq(v("__i"), rows_len), k.brk("rl")),
                                e.call(e.fld(v("__o"), "push"), row_of(v("__i"))),
                                k.set(v("__i"), k.add(v("__i"), g.us(1))),
                            )
                        ),
                        stage_push(e.ret(e.call_m0(v("__o"), "move"))),
                        finish(e.fld(v("rv"), "type")),
                    ),
                ),
            ),
        ),
    ]
    x.append(e.let("entries", e.list_new(entry_t)))
    x.append(e.foreach(v("k_queries"), "qe", e.seq(*per)))
    return x, e.call(e.eval_builtin("expr_record"), e.rec(p("loc", loc(e)), p("entries", v("entries"))))


def _migration_body(e):
    """`migration({rt, migration, callbacks})`: the host statements and the staged record `{migrate,
    get_schema_version}`."""
    g = _Gen(e)
    k = g.k
    v = e.v
    io = tasks.Io(e, k)
    label = LABEL + ".migration"
    expr_t = e.mb.types_expr()
    extra = [("migration", ("obj", e.lower(e.fld(v("mspec"), "type")))), ("callbacks", ("keyed", "wrapper"))]
    x = _rt_lets(e, label, extra)
    mo = v("k_migration")
    cbs = v("k_callbacks")

    def m(name):
        return e.call_m0(mo, name)

    newer = k.lt(v("ver"), k.num(e.lower(v("num")), "t_i64"))
    i64_enc = e.lower(e.fld(e.call_m(v("codecs"), "get", e.s("i64")), "enc"))
    set_version = k.if_(
        newer,
        e.let("__vt", g.owned_text("s_set")),
        e.let("__vo", g.call("pg_oids_new", e.tup())),
        e.call(e.fld(v("__vo"), "push"), k.num(20, "t_i32")),
        e.let("__vc", g.call("pg_columns_new", e.tup())),
        e.call(e.fld(v("__vc"), "push"), e.call(i64_enc, k.num(e.lower(v("num")), "t_i64"))),
        e.let("__vr", g.await_("run_call", v("c"), v("__vt"), v("__vo"), v("__vc"))),
    )
    latest = k.num(e.lower(e.fld(v("latest"), "v")), "t_i64")
    x += [
        _fail_errors(e, label, e.s("the migration"), m("errors")),
        *[_cstr(e, "s_" + n, e.s("gopu_m_" + n), m(n)) for n in ["lock", "unlock", "get_version", "set_version"]],
        e.let("s_set", v("s_set_version")),
        e.let("s_get", v("s_get_version")),
        # the init statements (both coroutines start with them)
        e.let("inits", e.list_new(expr_t)),
        e.let("ii", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            m("init"),
            "is",
            e.seq(
                _cstr(e, "cs", e.cat(e.s("gopu_m_init_"), e.to_str(e.fld(v("ii"), "v"))), v("is")),
                e.incr(e.fld(v("ii"), "v")),
                _push_stage(e, "inits", e.let("__it", g.owned_text("cs"))),
                _push_stage(e, "inits", e.let("__ir", g.exec_("__it"))),
            ),
        ),
        # the steps over the database's version `ver`: per newer version, its statements, the version set, its callback
        e.let("steps", e.list_new(expr_t)),
        e.let("latest", e.rec(p("v", e.mb.as_(e.n(-1), e.mb.types_long())))),
        e.let("vi", e.rec(p("v", e.int_of(0)))),
        e.let("used", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            m("numbers"),
            "num",
            e.seq(
                e.mb.set(e.fld(v("latest"), "v"), v("num")),
                e.let("si", e.rec(p("v", e.int_of(0)))),
                e.foreach(
                    e.call_m(m("statements"), "get", e.fld(v("vi"), "v")),
                    "st",
                    e.seq(
                        _cstr(
                            e,
                            "cs",
                            e.cat(e.s("gopu_m_"), e.to_str(v("num")), e.s("_"), e.to_str(e.fld(v("si"), "v"))),
                            v("st"),
                        ),
                        e.incr(e.fld(v("si"), "v")),
                        _push_stage(
                            e, "steps", k.if_(newer, e.let("__st", g.owned_text("cs")), e.let("__sr", g.exec_("__st")))
                        ),
                    ),
                ),
                _push_stage(e, "steps", set_version),
                e.let("cbk", index_key(e, v("num"))),
                e.if_only(
                    e.call_m(cbs, "has", v("cbk")),
                    e.seq(
                        e.incr(e.fld(v("used"), "v")),
                        e.let("cb", e.call_m(cbs, "get", v("cbk"))),
                        _push_stage(e, "steps", k.if_(newer, e.call(e.lower(v("cb")), v("c")))),
                    ),
                ),
                e.incr(e.fld(v("vi"), "v")),
            ),
        ),
        e.let("ncb", e.rec(p("v", e.int_of(0)))),
        e.foreach(cbs, "__cb", e.incr(e.fld(v("ncb"), "v"))),
        e.if_only(
            e.not_(e.eq(e.fld(v("used"), "v"), e.fld(v("ncb"), "v"))),
            _fail(e, label, e.s("a callback names a version the migration does not have")),
        ),
        _host_dep(
            e,
            "steps_co",
            "coro_dep",
            e.s("gopu_migrate_steps"),
            _strs(e, e.s("c"), e.s("ver")),
            _h_fn_t(e, _types(e, v("pg_conn_mut"), v("t_i64")), v("t_void")),
            _seq_expr(e, "steps"),
        ),
    ]
    # migrate(c): the init statements, then the crate's locked loop
    lock_loop = k.loop(
        "lk",
        *g.run_text("s_begin", "__b"),
        *g.run_text("s_lock", "__l"),
        k.if_(
            k.eq(e.fld(e.fld(v("__l"), "rows"), "len"), g.us(0)),
            *g.run_text("s_rollback", "__rb"),
            e.let("__w", io.await_op(io.ex("sleep", k.num(RETRY_MS, "t_u64")))),
            k.cont("lk"),
        ),
        # every failure after `begin` rolls the transaction back, then is rethrown (tokio's Transaction drop)
        e.mb.try_catch_finally(
            e.seq(
                e.let("__v", g.dec_i64("__l", "__l_t")),
                k.if_(k.gt(v("__v"), latest), g.throw("version", latest=latest, found=v("__v"))),
                e.call(e.lower(e.fld(v("steps_co"), "call")), e.tup(v("c"), v("__v"))),
                *g.run_text("s_unlock", "__u"),
                *g.run_text("s_commit", "__cm"),
                e.seq(),
            ),
            (
                "__me",
                g.lo("error"),
                e.seq(
                    *g.run_text("s_rollback", "__mr"),
                    e.call(e.lower(e.fld(v("lib"), "throw")), e.call_m0(v("__me"), "move")),
                ),
            ),
            None,
        ),
        k.brk("lk"),
    )
    none = g.call("i64_none", e.tup())
    get_version = e.ret(
        e.mb.labeled(
            "gv",
            e.seq(
                *g.run_text("s_get", "__g"),
                k.if_(k.eq(e.fld(e.fld(v("__g"), "rows"), "len"), g.us(0)), e.mb.return_to("gv", none)),
                e.let("__gv", g.dec_i64("__g", "__g_t")),
                e.mb.return_to(
                    "gv", e.if_else(k.eq(v("__gv"), k.num(-1, "t_i64")), none, g.call("i64_some", v("__gv")))
                ),
            ),
        )
    )
    for name, last, ret in [
        ("migrate", lock_loop, v("t_void")),
        ("get_schema_version", get_version, e.fld(e.call(e.fld(v("option"), "type"), v("t_i64")), "type")),
    ]:
        x += [
            e.let("body_" + name, e.list_new(expr_t)),
            e.foreach(v("inits"), "ie", e.push(v("body_" + name), v("ie"))),
            _push_stage(e, "body_" + name, last),
            _host_dep(
                e,
                name,
                "coro_dep",
                e.s("gopu_" + name),
                _strs(e, e.s("c")),
                _h_fn_t(e, _types(e, v("pg_conn_mut")), ret),
                _seq_expr(e, "body_" + name),
            ),
        ]
    return x, e.stage(e.lower(e.rec(p("migrate", v("migrate")), p("get_schema_version", v("get_schema_version")))))


def _callback_body(e):
    """`callback({rt, name, calls})`: the host statements and the staged coroutine awaiting `calls` in order."""
    v = e.v
    label = LABEL + ".callback"
    extra = [("name", "str"), ("calls", ("tuple", "wrapper", bound_type(e, "wrapper")))]
    x = _rt_lets(e, label, extra)
    x += [
        e.let("cb_steps", e.list_new(e.mb.types_expr())),
        e.foreach(v("k_calls"), "w", _push_stage(e, "cb_steps", e.call(e.lower(v("w")), v("c")))),
        _host_dep(
            e,
            "co",
            "coro_dep",
            e.cat(e.s("gopu_cb_"), v("k_name")),
            _strs(e, e.s("c")),
            _h_fn_t(e, _types(e, v("pg_conn_mut")), v("t_void")),
            _seq_expr(e, "cb_steps"),
        ),
    ]
    return x, e.stage(e.lower(v("co")))


def _codec_key(e, ty):
    """Host expression: the codec name of the good-ormning type `ty` (`<shape><base>`)."""
    base = e.match_of(e.fld(ty, "type", "type"), "__pp", None, *[(tag, e.dstr(b)) for tag, b in PRIM_BASES.items()])
    shape = e.if_else(
        e.fld(ty, "arr"),
        e.if_else(e.fld(ty, "opt"), e.dstr("arr_opt_"), e.dstr("arr_")),
        e.if_else(e.fld(ty, "opt"), e.dstr("opt_"), e.dstr("")),
    )
    return e.cat(shape, base)


def _spec_objects(e, top):
    """The spec objects (a built query, a migration: plain constants a const function takes) and the host functions
    making them: `query_spec(query_res)` -> `qspec`, `migration_spec(migration_res)` -> `mspec`."""
    v = e.v
    str_t = e.mb.types_string()
    elems = {"strs": str_t, "strss": e.list_type(str_t), "longs": e.mb.types_long()}
    types = {"str": str_t, "bool": e.mb.types_bool(), **{n: e.list_type(t_) for n, t_ in elems.items()}}
    for name, desc, fields in [("qspec", "query", QSPEC), ("mspec", "migration", MSPEC)]:
        def_obj(e, top, name, "good-ormning-pg-uv " + desc, e.rec(*[p(n, types[t_]) for n, t_ in fields]))
        for n, t_ in fields:
            accessor(e, top, name, n, types[t_])

    def empty(kind):
        if kind == "str":
            return e.dstr("")
        if kind == "bool":
            return e.mb.as_(e.b(False), e.mb.types_bool())
        return e.list_new(elems[kind])

    def failed(obj, fields):
        """The spec of a failed build: empty but for its `errors` (the build's messages, `r`)."""
        return mk(e, obj, *[p(n, v("r") if n == "errors" else empty(t_)) for n, t_ in fields])

    record = e.if_else(
        e.fld(e.fld(v("r"), "res_name"), "is_some"),
        e.mb.as_(e.b(True), e.mb.types_bool()),
        e.not_(e.eq(e.fld(v("ns"), "len"), e.int_of(1))),
    )
    res = e.match_of(e.fld(v("r"), "res_count"), "__rc", None, *[(t_, e.dstr(t_)) for t_ in RES_COUNTS])

    def pos(i):
        return e.cat(e.s("p"), e.to_str(i))

    def q_ok(order):
        """The qspec of the built query `r`, its function's arguments in first-appearance order, or (`order`, a host
        list of names) sorted by their position in `order`, the unlisted ones first (the crate's `arg_order`)."""
        if order is None:
            args = [e.let("as", v("all"))]
        else:
            listed = e.foreach(
                order, "on", e.if_only(e.eq(v("on"), e.fld(v("pa"), "name")), e.incr(e.fld(v("ls"), "v")))
            )
            args = [
                e.let("as", _strs(e)),
                e.let("ai", e.rec(p("v", e.int_of(0)))),
                e.foreach(
                    e.fld(v("r"), "args"),
                    "pa",
                    e.seq(
                        e.let("ls", e.rec(p("v", e.int_of(0)))),
                        listed,
                        e.if_only(e.eq(e.fld(v("ls"), "v"), e.int_of(0)), e.push(v("as"), pos(e.fld(v("ai"), "v")))),
                        e.incr(e.fld(v("ai"), "v")),
                    ),
                ),
                e.foreach(
                    order,
                    "on",
                    e.seq(
                        e.let("aj", e.rec(p("v", e.int_of(0)))),
                        e.foreach(
                            e.fld(v("r"), "args"),
                            "pa",
                            e.seq(
                                e.if_only(
                                    e.eq(v("on"), e.fld(v("pa"), "name")), e.push(v("as"), pos(e.fld(v("aj"), "v")))
                                ),
                                e.incr(e.fld(v("aj"), "v")),
                            ),
                        ),
                    ),
                ),
            ]
        return q_body(args)

    def q_body(args):
        return e.seq(
            e.let("ps", _strs(e)),
            e.let("all", _strs(e)),
            e.foreach(
                e.fld(v("r"), "args"),
                "pa",
                e.seq(
                    e.push(v("all"), pos(e.fld(v("ps"), "len"))),
                    e.push(v("ps"), _codec_key(e, e.fld(v("pa"), "type"))),
                ),
            ),
            *args,
            e.let("os", _strs(e)),
            e.let("ns", _strs(e)),
            e.foreach(
                e.fld(v("r"), "returns"),
                "pc",
                e.seq(e.push(v("os"), _codec_key(e, e.fld(v("pc"), "type"))), e.push(v("ns"), e.fld(v("pc"), "name"))),
            ),
            e.mb.return_to(
                "__so",
                mk(
                    e,
                    "qspec",
                    p("sql", e.fld(v("r"), "sql")),
                    p("params", v("ps")),
                    p("args", v("as")),
                    p("outs", v("os")),
                    p("names", v("ns")),
                    p("res", res),
                    p("record", record),
                    p("errors", _strs(e)),
                ),
            ),
        )

    m_ok = e.seq(
        e.let("nums", e.list_new(e.mb.types_long())),
        e.let("sts", e.list_new(e.list_type(str_t))),
        e.foreach(
            e.fld(v("r"), "versions"),
            "mv",
            e.seq(e.push(v("nums"), e.fld(v("mv"), "version")), e.push(v("sts"), e.fld(v("mv"), "statements"))),
        ),
        e.mb.return_to(
            "__so",
            mk(
                e,
                "mspec",
                *[p(n, e.fld(v("r"), n)) for n in ["init", "get_version", "set_version", "lock", "unlock"]],
                p("numbers", v("nums")),
                p("statements", v("sts")),
                p("errors", _strs(e)),
            ),
        ),
    )
    q_t = e.fld(v("gop"), "query_res", "type")
    ordered_t = e.rec(p("query", q_t), p("order", e.list_type(str_t)))
    for name, obj, arg_t, built, ok, fields in [
        ("query_spec", "qspec", q_t, v("arg"), q_ok(None), QSPEC),
        ("query_spec_ordered", "qspec", ordered_t, e.fld(v("arg"), "query"), q_ok(e.fld(v("arg"), "order")), QSPEC),
        ("migration_spec", "mspec", e.fld(v("gop"), "migration_res", "type"), v("arg"), m_ok, MSPEC),
    ]:
        spec = e.match_of(built, "r", None, ("ok", e.mb.labeled("__so", ok)), ("err", failed(obj, fields)))
        set_func(e, top, LABEL, name, arg_t, t(e, obj), e.seq(e.let("__s", spec), e.ret(v("__s"))))


def cf(e, top, label, name, x, staged):
    """The const function `name` (`label` its qualified name; its binding `<name>_b`, in the definition set `d`) over
    the host statements `x`, yielding the constant `staged` evaluates to; it declares the module-level exception
    type (the dependencies' misuse)."""
    top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s(label))))
    result = ret_m(e, ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), staged))))
    top.append(
        e.call_m(
            e.v(name + "_b"),
            "impl",
            e.rec(
                p("impl_body", e.stage(body(e, *x, result))),
                p("exception_type", e.option_type_some(errs_t(e))),
                p("description", e.opt_none(e.mb.types_string())),
            ),
        )
    )


def module(e):
    top = []
    _TG.imports(e, top, libs=("vec", "option", "union"))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("t_u8", e.fld(e.v("lib"), "u8")))
    tasks.bind_text(e, top)
    top.append(e.let("gop", e.import_local("gop", pg.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _spec_objects(e, top)
    x, members = _runtime_body(e)
    cf(e, top, LABEL + ".runtime", "runtime", x, e.stage(e.lower(e.rec(*[p(m_, e.v(m_)) for m_ in members]))))
    for name, fn in [("queries", _queries_body), ("migration", _migration_body), ("callback", _callback_body)]:
        x, staged = fn(e)
        cf(e, top, LABEL + "." + name, name, x, staged)
    top.append(e.finish(e.v("d")))
    exported = [p(n, e.fld(e.v(n + "_b"), "func")) for n in ["runtime", "queries", "migration", "callback"]]
    top.append(e.ret(e.rec(*exported, *[p(n, e.v(n)) for n in ["query_spec", "query_spec_ordered", "migration_spec"]])))
    return top
