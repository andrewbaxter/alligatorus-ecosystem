# good-ormning

A port of the Rust crate [good-ormning](https://github.com/andrewbaxter/good-ormning) (good-ormning-core 0.8.1):
schema versions as pure metadata, the SQL that initializes a database and migrates it from version to version, and a
query builder that type checks a query against a version and yields its parameterized SQL with the parameters' and
results' types. Everything here is single-stage dynamic code (it runs at compile time, on the dynamic target);
nothing is staged or lowered. A const-time wrapper that turns versions and queries into typed target functions is
meant to be built on top.

Builders in `builders/ormning/`, modules in `code/ormning/`, tests in `tests/ormning/`:

- `good-ormning-sqlite.atz` — SQLite.
- `good-ormning-pg.atz` — PostgreSQL.
- `good-ormning-mariadb.atz` — MariaDB.

The three modules have the same shape; this page describes the SQLite one and the dialect sections list where the
others differ (they differ where the crate's dialects do).

## What is ported and what is not

Ported: the dialects' types, schema version builders (tables, fields, indices, constraints, custom types), the graph
migration (`graphmigrate`: diffing two versions and ordering creates, deletes and updates), the migration half of
the crate's `generate` (version checks, statements per version, the `__good_version` bookkeeping SQL), the query
ASTs with their builders, type checking and SQL rendering (`query/*.rs`), the expression helpers (`helpers.rs`) and
the query half of `generate` (result naming checks).

Not ported, because they are about generating Rust: the Rust code generation (`generate_query_functions`, the
`migrate` function's body, connection wrappers), the runtime (`good_ormning::runtime`), the SQL parser behind the
`good_query!` macros, and the database importer. The Rust-library-specific type variants are library-neutral:
`UtcTimeSChrono`/`UtcTimeSJiff` are `utctime_s` (integer seconds), `UtcTimeMsChrono`/`UtcTimeMsJiff` are `utctime_ms`
(text with milliseconds), `FixedOffsetTimeChrono` is `fixed_offset_time` (RFC 3339 text); time literals take
milliseconds since the epoch (and an offset in minutes) instead of chrono/jiff values. A custom type's Rust type name
is an opaque `custom` name for the wrapper to map. The `good_version` format migrations of the Rust runtime (fixing
time texts written by older good-ormning versions) are not ported.

Differences on purpose:
- Migration defaults (`fields.migrate_fill`) take any expression instead of the crate's serializable subset
  (`SerialExpr`); the crate's checks still apply (the default must type check against the field with no fields in
  scope and must have no parameters, which `SerialExpr` made unreachable).
- Errors are values: `migrate` and `build_query` yield unions `ok(...)` / `err(list(string))` where the crate returns
  `Result<_, Vec<String>>`; misuse of the builders (a duplicate table or field, a change to a built version) panics as
  the crate's builders do.
- Expression results whose Rust codegen would have been a scalar (one unnamed-struct column) are still reported as a
  one-element column list; the wrapper decides.

The output is checked byte for byte against the crate: `builders/ormning/oracle.py` writes a Rust program over the
original crate that prints, for every case of `<dialect>_spec.py`, what the crate produces; that output is the test's
`.expected` file and the test module (`<dialect>_test.py`, built from the same spec) must log the same. To regenerate:

    python3 -m builders.ormning.oracle sqlite DIR path/to/good-ormning-core-0.8.1
    (cd DIR && cargo run -q --offline) > tests/ormning/good-ormning-sqlite-test.expected

The crate's own sqlite integration tests (good-ormning's `source/integration_tests`, `build_sqlite.rs` and
`tests/sqlite.rs`) are ported in `builders/ormning/sqlite_db_spec.py` and run on a real database:
each case is an llvm app over `sqlite-3.51.atz` and `sqlite-rarray-3.51.atz` (`good-ormning-sqlite-db-<case>.atz`, run by
`tests/ormning/good-ormning-sqlite-db-<case>.att`; a failed check prints `fail <case>: <check>`) whose SQL (migration scripts per version,
query texts) is built at compile time by good-ormning-sqlite.atz; at run time each case migrates a fresh in-memory
database version by version and runs its queries, parameters bound by name, rows checked value by value (the steps
between two migrations are the crate's migrate callback). The `good_query!` SQL of the crate's tests is written as
the query trees its macro parser would produce. Array parameters are bound as `sqlite-rarray-3.51.atz` arrays (the
port of rusqlite's `rarray` module, registered on each case's connection) and read by the queries through
`rarray(?N)`, as the crate's are. 79 of the 81 tests are ported (74 cases: the chrono and jiff variants of the time
tests are one case each, `test_good_query_combinations` is two); not ported: `test_generated_query_functions_compile`
(Rust only) and `test_migrate_good_version_utctime_ms` (the runtime's old time format); `test_fixes_sqlite`'s check
of a Rust runtime error is left out.

## API (good-ormning-sqlite.atz)

Functions taking a receiver take it first in a tuple (`(table, "name", type)`), so they read well with a pipe.

### Types

- `types.<t>(())` -> `types.type` for `t` in `auto`, `bool`, `bytes`, `f32`, `f64`, `i16`, `i32`, `i64`, `str`, `u32`,
  `utctime_ms`, `utctime_s`; `types.opt(t)`, `types.arr(t)` are copies with the flag set. A type is the record
  `{arr, opt, type: {custom: option(string), type: types.prim}}`; `prims.<p>(())` make the primitive kinds (including
  the untyped literal kinds `any_int`, `any_float`, `any_null` and `fixed_offset_time`).
- `fields.<t>(())` -> `fields.type` (a field type: `{type, migration_default: option(expr)}`), `fields.opt(ft)`,
  `fields.migrate_fill((ft, expr))` (the value existing rows get when the field is added).
- `type_debug(t)`: the crate's Debug text of a type, for messages and logs.

### Versions

- `version.new(())` -> version; `version.table((v, id))` -> table; `version.custom_type((v, id, custom, base))` ->
  custom type (`custom` the opaque name, `base` its storage type); `version.build(v)` seals the version (the crate's
  `build()`; any later change panics).
- `table.field((t, id, field_type))` -> field; `table.rowid_field((t, option(sql_name)))` -> the rowid field (key
  `rowid`; with a name it is an `integer primary key` alias column); `table.index((t, id, list(field)))`,
  `table.unique_index(...)` -> index; `table.primary_key((t, id, list(field)))`,
  `table.foreign_key((t, id, list((local, remote))))` -> constraint.
- `<x>.renamed_from((x, old_id))` for tables, fields, indices, constraints and custom types: the object had that id
  in the previous version (migrations rename instead of recreating).
- `custom_type.field_type(c)` -> the field type of a custom type.

### Migrations

`migrate(list((version_number, version)))` -> `migration_res`: `ok({init, get_version, set_version, versions})` with
`init` the statements creating the version table, `get_version` the query reading the current version,
`set_version` the update storing a version (one `i64` parameter) and `versions` a list of `{version, statements}`:
the statements migrating from the previous version (from nothing for the first); or `err(list(string))` with every
problem found (non-consecutive versions, changes SQLite can't make in place, missing defaults, changes that depend
on each other and need splitting across versions, ...). A runtime applies, in a transaction, the statements of every
version after the database's and then `set_version`.

### Expressions

`expr.<lit>(value)` literals: `lit_i16` (short), `lit_i32` (int), `lit_i64`, `lit_auto`, `lit_any_int` (long),
`lit_u32` (uint), `lit_f32` (float), `lit_f64`, `lit_any_float` (double), `lit_bool`, `lit_string`, `lit_bytes`
(`list(ubyte)`), `lit_utctime_s` (seconds), `lit_utctime_ms` (milliseconds), `lit_fixed_offset_time`
(`expr.fixed_offset((ms, offset_minutes))`), `lit_null(type)` (the type of the null), `lit_array(list(expr))`.
Others: `field(field)`, `field_ref((table_id_or_alias, field_id))`, `param((name, type))` (a query parameter),
`bin_op((left, binop, right))`, `bin_op_chain((binop, list(expr)))`, `prefix_op((prefix_op, expr))`, `paren(e)`,
`between((e, negated, low, high))`, `like((e, pattern, option(escape), glob))`, `case((option(operand),
list((cond, result)), option(else)))`, `cast((e, type))`, `collate((e, name))`, `exists(select)`, `select(select)`,
`window((e, partition_by, list((e, order)), option(window_frame)))` with `window_frame((frame_type, start,
option(end), option(frame_exclude)))`, and `call(expr.call_type record)`: a function call whose result type comes
from its `compute_type`.
Helpers: `and(list)`, `or(list)`, `field_param((name, field))` (a parameter typed like the field),
`field_eq((param_name, field))` and `field_gt`/`gte`/`lt`/`lte`, `set_field((param_name, field))` -> `(field,
param)`.
Enum values are made by functions: `binop.<op>(())`, `prefix_op.<op>(())`, `order.<o>(())`, `frame_type.<t>(())`,
`frame_exclude.<x>(())`, `frame_bound.<b>(())` (`following`/`preceding` take an expression).

Functions (`fns`): `avg`, `count`, `count_distinct`, `max`, `min`, `sum`, `dense_rank(())`, `rank(())`,
`row_number(())`, `coalesce(list)`, `nullif((a, b))`, `str_to_str((name, e))` (`lower`, `upper`, `trim`, ...),
`length`, `abs`, `fixed((name, args, prim, fns.opt.<never|any_arg|always>(())))`, `same_as_first((name, args))`,
`as_utc(e)` (fixed-offset time to UTC text). A function of one's own is `expr.call` with an object implementing the
interface `fns.compute_type`: `compute((ctx, path, arg_types))` yields the result type (a list of
`fns.bt_type` records, one per column), reporting problems through `ctx.errs(()).err((path, message))`;
`fns.compute_type_const(type)` is the constant rule; `fns.assert_scalar` and `fns.check_general_same_type` are the
crate's checks for such rules.

### Queries

- `select.new(table)` / `select.new_from(source.named((join_source, option(alias), option(index_hint))))` -> select;
  methods `return_(e)`, `return_field(f)`, `return_fields(list(f))`, `return_named((name, e))`, `returns(list)`,
  `where_(e)`, `join(source.join((join_type, named_source, option(on))))`, `group(list(e))`, `having(e)`,
  `order((e, order))`, `orders(list)`, `limit(e)`, `offset(e)`, `distinct(bool)`, `junction(junction.new((op,
  body)))`, `with(with((list(cte), recursive)))`.
- `select_body.new(table)` / `new_from(...)`: the crate's `SelectBody` (CTE and junction bodies), with the same
  methods minus `having`/`with`.
- `insert.new((table, list((field, expr))))` with `return_*`, `on_conflict_do_nothing(())`,
  `on_conflict_do_update((list(field), list((field, expr))))`, `on_conflict(insert_conflict.<or_ignore|...>(()))`,
  `source(insert_source.rows((fields, rows)) | insert_source.select((fields, select)))`.
- `update.new((table, list((field, expr))))` with `where_`, `return_*`, `alias`, `from(named_source)`, `index_hint`.
- `delete.new(table)` with `where_`, `return_*`, `alias`, `using`, `index_hint`, `with`.
- Sources: `source.table(t)`, `source.table_id(id)` (a CTE), `source.subsel(select)`, `source.func((name, args))`
  (`rarray`), `source.nested((named_source, list(join)))`, `source.empty(())`; select bodies use `source.sb_*`.
- CTEs: `cte.new((id, body))` with methods `column((name, type))`, `column_inferred(name)`, `body_junction(j)`; a
  query body is `<kind>.body(q)`.
- `<kind>.build_query((q, name, res_count.<many|maybe_one|none|one>(())))` (and `build_query_named_res((q, name,
  res_count, res_name))`) -> query.
- `build_query((version, query))` -> `query_res`: `ok({name, sql, args, returns, res_count, res_name})` with `sql`
  the statement (`?N` placeholders), `args` the parameters in placeholder order (`{name, type}`), `returns` the result
  columns (`{name, type}`); or `err(list(string))`.
- `insert.build_migration((insert, version))` (and update/delete): the statement's SQL against a version, errors
  ignored, for data migrations between versions.

## good-ormning-pg.atz (PostgreSQL)

Same layout as SQLite, with the crate's pg differences:
- Types: pg SQL names (`bigserial`, `smallint`, `bytea`, `timestamp with time zone`, ...), an extra untyped `any_time`;
  `i16` with an untyped integer unifies to `i32`. No `rowid_field`, no index hints, no `as_utc`.
- Migrations change fields in place (rename, set/drop not null, set type), constraints are named and can be added,
  dropped and renamed, indices renamed, foreign keys track the remote table's unique keys; defaults render as
  `not null default <expr>` followed by `drop default`; `set_version` uses `$1`.
- Expressions: `$N` parameters, `array [ ... ]`, `( e :: type )` casts, `= any ( ... )` / `<> all ( ... )` for array
  operands, plus `expr.tuple`, `expr.is_json` (with `json_kind`) and ilike (`like`'s flag). The field helpers are named
  `eq_field`, `gt_field`, ... as in the crate; `fns.sum` widens integers to `i64`, `fns.length` yields `i32`.
- Queries: `source.lateral(select)`, `source.func((name, args, with_ordinality, columns))` (`unnest`,
  `generate_series`), select `distinct_on(list)`, `fetch(select.fetch((option(qty), with_ties)))`,
  `lock(select.lock((strength, of, wait)))`, junctions including `except_all`/`intersect_all`, CTE bodies of any query
  kind (no body junctions), insert conflicts `do_nothing`, `do_nothing_on`, `do_update` (target required),
  `delete.using` renders SQL. `new_select` aliases the table as its own id (`"t" as "t"`), as the crate does.

## good-ormning-mariadb.atz (MariaDB)

Same layout, with the crate's mariadb differences:
- Backtick identifiers (doubled inside); MariaDB's types (no array flag; time types `date`/`datetime`/`time`, decimals
  with precision/scale, sized strings/blobs, `u64`, ...); the primary key is always named `PRIMARY`
  (`table.primary_key((t, fields))`); foreign keys take `on_delete`/`on_update` (`fk_action`).
- `migrate` also runs `generate`'s per-version validation (precision, scale, lengths, auto increment, keys, set
  null), and each version carries the crate's FNV `hash` (used to resume an interrupted migration); the result adds
  the `lock`, `unlock`, `set_step` and `get_schema_version` SQL.
- Queries: `query_out.parts` is the SQL split at parameter markers exactly as `generate` splits it (text and
  `arg` parts alternating; a list parameter or an `unnest` table parameter expands at run time), with `args` the
  parameter declarations. Joins take `join_condition` (`natural`, `on`, `using`) and `comma`; sources include
  `unnest((param, types, with_ordinality, columns))`; select has `fetch`, `first`, `lock`, named `window`s; insert has
  `ignore`, `replace`, `on_duplicate_key_update`; update and delete have `order`/`limit`/`join` (update has no
  returning, its `build_query` takes no result count); delete has `target`.
- Where the crate iterates hash maps (the column a multi-column `natural`/`using` join picks, the order of several
  "missing in insert" errors) the port uses declaration order; the crate's order is unspecified there.
