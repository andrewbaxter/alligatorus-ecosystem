# jiff

A port of the Rust datetime library [jiff](https://github.com/BurntSushi/jiff), pinned at **jiff 0.2.38** with
**jiff-core 0.1.2** (the sources in the cargo registry: `~/.cargo/registry/src/*/jiff-0.2.38`,
`.../jiff-core-0.1.2`; 0.2.39's `jiff-static` is not in the local registry, so the oracle can't build 0.2.39).

Builders in `builders/jiff/`, modules in `code/jiff/`, tests in `tests/jiff/`.

## Shape: one logic core, one kit per target

Like `json.atz` and the target matrix (`matrix.atz` + `kit_*.py`), the datetime logic is written once and every
target gives it a representation.

- `jiff.atz` is the core: one const function per jiff function (`jiff.<name>`). Called from inside a target
  function body with a record of ops (values of the caller's target), it stages the function's body in the caller's
  context, so the code belongs to whatever target the caller builds for. The bodies use only the standard forms
  of the target matrix (operators, `as` from constants, `x.wrap(T)`, `if`, `loop`/`labeled`, `match`, struct fields,
  calls): code written that way works on every target.
- `builders/jiff/spec.py` declares the library: its structs (a jiff value type: `Date {year, month, day}`, ...),
  its error union, and its functions (name, parameters, return type, whether it fails, the functions it calls, and
  its body generator). Everything else derives from the spec: `jiff.atz`'s exports, every kit's declarations and
  definitions, the tests.
- A kit (`jiff-<target>.atz`, `builders/jiff/kit_<target>.py`) defines the spec's structs and error union as its
  target's declarations and each function as a target function whose body is the core's const function call.
  Apps import the kit and call the functions; on the library targets (wat, llvm, js) the functions are function
  dependencies, so an app gets only those it uses.

### Ops a body is staged over

- `t_<prim>`: the target's type for each abstract prim of the spec (`i8 i16 i32 i64 bool`).
- `s_<struct>`: each struct's type (a record literal cast to it constructs one).
- `n_<enum>`: each enum (a Rust enum without payloads: `weekday`, ...), a union of payload-less variants.
- `e`: the error union; `r_<ty>`: the result union of each fallible function's return type, `ok(T) | err(e)`.
- `f_<fn>`: each function the body calls.
- the function's parameters by name.

A body is a block labeled `fn` whose value is the function's (in the language a `return` leaves the innermost block,
so a body leaves through the label). A call of a fallible function matches its result and returns an `err` at
once (Rust's `?`).

### Per-target base functionality

| | ints | bool | struct | union (enum, error, result) |
|---|---|---|---|---|
| dynamic | `byte short int long` | `bool` | declared record | definition-set union |
| wat | `i8 i16 i32 i64` | `i1` | named `wasm.record` (by value) | union-wasm.atz |
| llvm | `i8 i16 i32 i64` | `i1` | named `llvm.record` (by value) | union-llvm.atz |
| js | `bigint` for every int (js's exact integer; `/` truncates as Rust's does) | `bool` | `js.record` | `js.tagged` |

Errors are values on every target: a fallible function returns its result union, as Rust's `Result` (wat 2.0 has
no exceptions, and one error channel keeps the core free of per-target code).

Conversions between int widths are `x.wrap(T)` (identity on js). Rust's checked arithmetic (jiff returns errors on
overflow rather than wrapping) is written as range checks before the operation, which hold whether the target wraps
(native) or is unbounded (js bigint). jiff's `i128` nanosecond arithmetic is done in (seconds, nanoseconds) pairs.

### Errors

jiff's `Error` is a chain of messages; the port keeps the error *kinds* as the `error` union (a range error names the
bounded quantity and its value and bounds; special bounds errors name their inputs; parse errors name the format
and position), so callers match on them (`bounds` carries the bound's index in `spec.BOUNDS`, jiff-core's table, with its
`what` text and range). Error text (the messages jiff prints) is not ported: an error is its kind. A context jiff
adds is kept as its own variant where it tells errors apart, otherwise the function names it and the wrapped error is
returned (each area module's docstring lists its choices, and the variants on jiff's paths that no input reaches).
Tests check kinds, never text.

## Testing: oracle values

Test cases are data, in each area module (`CASES`): a function and its arguments. The oracle (`python3 -m
builders.jiff.oracle DIR`) writes a Rust program over the real crates (each area's `ORACLE` templates) that
evaluates every case and prints the result (a value, or the error's text, mapped to the error variant by
`oracle.error_of`); the results are checked in as `builders/jiff/expected.json`. Each kit
has a test root (`jiff-<target>-test.atz`) that calls every case and compares the result with the expected one,
exiting (or panicking, on dynamic) with the failing case's index, as the target matrix does; `tests/jiff/*.att`
run them.

## Scope

jiff's public API, implemented with jiff-core's algorithms (spec.AREAS, one area module each):

- civil: `Date`, `Time`, `DateTime`, `Weekday`, `ISOWeekDate`, eras, the `with` builders; `Timestamp`,
  `SignedDuration`, `Offset`; `i128` arithmetic (int128.py) and `std::time::Duration` (jiff's unsigned durations:
  unsigned_duration.py, its API, conversions, `*_unsigned_duration` arithmetic and formats)
- `Span`, units, rounding, totals, calendar arithmetic relative to civil (relative.py) and zoned (zoned_relative.py)
  datetimes; series (`series(period)` and the iterators, series.py)
- time zones: fixed offsets, POSIX TZ strings, TZif data, ambiguity resolution and transitions (tz.py); `Zoned` and
  its arithmetic; jiff's zic (zic.py, the source parser) and IANA's zic.c (zic_compiler.py), and the bundled database
  (tzdb.py: `TimeZone::get`, the types' `in_tz`)
- formats: Temporal / RFC 9557 / ISO 8601 (printer and parser), RFC 2822, `strftime`/`strptime`, the friendly
  duration format (printer and parser), and the `Display`/`FromStr` forms over them

Not ported: serde, `std::time::SystemTime` interop, the system clock and zone (`Timestamp::now`, `Zoned::now`,
`TimeZone::system`/`try_system`), Windows/Android system time zone discovery, `jiff-static`'s proc macros (the
compile-time database build replaces them), logging, error text, f32 methods (no f32 prim), the panicking forms whose
fallible twin is identical once panics are errors, the `into_*` forms (the `to_*` ones without ownership).

## Compiler changes

The port needed, on the compiler (all on master or the jiff branch): dynamic records over 255 JVM parameter slots
(98621952: a no-argument constructor, fields set after); constant containers cast to dynamic types as data, not
per-element code (constlist, the tzdb's lists); composite class names bounded (eabed1b0: the dynamic export record of
about 1100 slots made a class name past 65535 bytes). Ecosystem-side: the wat target's trap after an `if`/`loop` all
of whose arms leave, and `target_mb`'s flat split/join reading a struct local's leaves out of their places
(matrix cases C7, D10).

## Compiler limits worked around (to review)

- one staged body can't exceed what a root method chunk holds ("method body cannot be split: no chunk boundary
  within 32000 bytes"): the wat/llvm/js test roots spread their cases over functions of at most
  `roots.CHUNK_SIZE` bytes of case expressions each;
- a module's root class can't exceed the JVM class size: one test root per target, area and part (`table.PARTS`, at
  most `table.PART_CASES` cases a part);
- the whole tests/jiff suite needs a larger runner heap (`AT_JAVA_OPTS=-Xmx10g`);
- on wasm (wasi `proc_exit`) a failing case index above 125 shows as an invalid exit status (still a failure).

## Status

2026-11-14: every area of the scope above ported, about 1200 functions, 342 error variants and 21187 oracle cases,
green on dynamic, wat, llvm and js (one test root per target, area and part; zic_compiler and tzdb_compile are
dynamic-only: they run where the compiler does).

## Layout

`builders/jiff/`: `spec.py` (declarations, bounds table, `AREAS`), `core.py` (jiff.atz, `Ctx`), `zicc_lang.py` (a
C-like statement language compiled to `Ctx` calls, for the larger bodies), `kit.py` + `kit_dynamic.py`,
`kit_native.py` (wat, llvm), `kit_js.py`, `checks.py` + `roots.py` + `table.py` (test roots), `cases.py` +
`oracle.py` (expected.json). The areas, in definition order: `int128.py`, `text.py`, `civil.py`, `time.py`,
`duration.py`, `offset.py`, `timestamp.py`, `round.py`, `span.py`, `relative.py`, `posix.py`, `tzif.py`, `zic.py`,
`tz.py`, `zoned.py`, `zoned_arith.py`, `zoned_relative.py`, `zic_compiler.py`, `tzdb.py`, `tzdb_compile.py`,
`fmt_util.py` (the formats' shared helpers), `fmt_temporal.py`, `fmt_rfc2822.py`, `fmt_temporal_parse.py`,
`fmt_strtime.py`, `fmt_strtime_parse.py`, `fmt_friendly.py`, `fmt_friendly_parse.py`, `unsigned_duration.py`,
`series.py`. Data and other modules: `tz_data.py`, `tzif_data.py` (TZif test data), `zic_db.py` (the whole-database
zic root), `tzdb_module.py` (jiff-tzdb.atz). Test roots: `tests/jiff/jiff-<target>-test-<area>-<part>.att`.

## Text

The core reads and writes UTF-8 bytes on every target, through kit functions over two opaque types: `text` (input:
`text_len(t)`, `text_byte(t, i)`) and `sink` (output: `sink_push(w, b)`). The kits convert at the public API:

| | text in | text out |
|---|---|---|
| wat, llvm | `str` (slice.atz's `slice(u8)`) read directly | appended to the caller's `bytes_mut` (vec.atz's `vec(u8)` borrowed mutably), a `str` view of what was appended returned (text-wasm.atz's convention) |
| js | `string`, encoded by `TextEncoder` into a `Uint8Array` | a growable byte buffer, decoded by `TextDecoder` into a `string` |
| dynamic | `string`, `eval.str_utf8` | `list(ubyte)`, `eval.str_from_utf8` |

## Decisions (user, 2026-11-11)

- `f64` is a prim (it exists on every target: dynamic `double`, wat/llvm `f64`, js `number`).
- `i128` is target-specific: each target's own 128-bit integer where it has one (llvm `i128`, js `bigint`), the
  target's own representation where it has none.
- `Option` returns use the targets' real options (`types.option`, option-wasm/option-llvm, js some/none tagged).
- Methods that panic in jiff return an error instead.
- Text formats take and return the target's string type (not json.atz's byte reader/writer ops: json is a binary
  format, text formats are not).
- The time zone database is imported (`import_git` of the IANA tz source, as webidl imports webref) and compiled to
  TZif by the module itself: jiff's `zic` (src/tz/zic.rs) is ported.

## zic's compiler (zic_compiler.py, zic_db.py)

The compile half of the tz database import is a port of IANA's zic.c (tzcode 2026e) as `zic -b fat` runs it, not of
jiff's zic.rs: its output is byte-identical to IANA's zic, and zic.rs parses the source differently (keyword
prefixes, sscanf-style numbers, quotes, years, `%z`) and makes no TZif. The area is dynamic-only (`KITS`): it runs
where the compiler does, the other kits get its TZif bytes as data. `zic_compile(files)` gives the output files
sorted by name (TZif bytes, a Link's target); errors are zic's first error (a variant per message, located by file
index and line). The oracle is IANA's zic run per case; jiff-dynamic-test-zic_compiler-db.att compiles the whole
database (eggert/tz at zic_db.TZ_COMMIT, read at compile time) and compares every file with zic's
(zic_db_expected.json, written by the oracle).

## The bundled time zone database (tzdb.py, tzdb_compile.py, tzdb_module.py)

jiff's `TimeZoneDatabase` with jiff-tzdb's bundled data, over the database this module compiles itself: tz at
zic_db.TZ_COMMIT through `zic_compile` (`-b fat`), not jiff-tzdb's slim data. A database is a value, the enum
`time_zone_database = none | bundled(tzdb)`; `tzdb` is a kit type (`spec.KIT_TYPES`) read by the kit functions
`tzdb_len`, `tzdb_name` and `tzdb_tzif` (names in jiff-tzdb's order, ASCII case-insensitive; identical TZif data
stored once, so a link shares its target's). Lookups (`time_zone_database_get`: `UTC`/`Etc/Unknown` specials, binary
search, the database's own spelling as the zone's name), `available_len/get`, `is_definitively_empty` and `to_offset`
are core functions on every target.

- Build, once per compile: jiff-tzdb.atz (registry, tzdb_module.py) runs `tzdb_bundle_compile(files)` (dynamic-only
  area `tzdb_compile`: zic_compile, jiff's order, dedup) at its module level, flattens the resulting
  `tzdb_bundle{names, tzifs, index}` once (`tzdb_module.flat_lets`) and exports three primitive lists (constants):
  `tzdb_name_bytes` (the names' bytes), `tzdb_data_bytes` (the stored TZif data's bytes) and `tzdb_index` (four per
  name: name start/end, data start/end). Kits import exactly these (`tzdb_module.lists`): a constant list of
  primitives converts as one block, where a list of lists would convert per element (and blew the JVM class size
  limit of the llvm kit's module). jiff-dynamic.atz can't build it (it imports
  jiff-tzdb.atz, and a definition set's function can't be called at the module level of the module defining it):
  the build uses jiff-dynamic-build.atz, the dynamic kit of `tzdb_bundle_compile` and its callees alone
  (kit_dynamic.module "build", `BUILD_ROOTS`).
- The default database: the kit function `tzdb_bundled()` on every kit; the dynamic kit's is a fieldless record,
  its `tzdb_len/name/tzif` reading the imported constant lists in place (copying only the returned name or data),
  the other kits' make the record of views below. `tz_db()` is jiff's `tz::db()`: `bundled` of it
  (a port reads no system zoneinfo: jiff's default without `tzdb-zoneinfo`); `time_zone_get(name)` (`TimeZone::get`)
  and `timestamp_in_tz`, `zoned_in_tz`, `datetime_in_tz`, `date_in_tz` (each type's `in_tz`) look up in it.
  `TimeZone::try_system`/`system` are not ported: they read the OS's configuration (`TZ`, /etc/localtime), which a
  port has none of; they don't reduce to the database.
- Data on wat, llvm and js: jiff-tzdb.atz's three flat lists, each a data dependency: `data_dep` on wat and
  llvm (a data segment / constant global), js.atz's `data_dep` on js (a module-level `const` typed array, defined
  once per app by identity, `Uint8Array`/`Int32Array`). `tzdb_bundled()` makes the kit's record of views on them
  (`str`/`slice(i32)` on wat and llvm, `Uint8Array`/`Int32Array` on js); a name or a zone's data is a sub-view, never
  a copy.
- Tests: area `tzdb` (3 parts per target): every name through `available_get`, lookups in any case, the specials,
  errors, data compared with zic's fat output; the default database's lookups and `in_tz` across zones (gaps, folds,
  the range limits, unknown names). A zoned result's zone is remade from the fat data (`tzdb_zoned`), its datetime
  and offset checked unchanged. The oracle is jiff with `tzdb-bundle-always` (jiff-tzdb 0.1.9) for
  names and lookup, `TimeZone::tzif(name, fat bytes)` for the data.
