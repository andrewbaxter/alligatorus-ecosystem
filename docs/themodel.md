# themodel, model-json, inarybay

Started 2026-11-09. Builders in `builders/model/`, modules in `code/model/`, tests in `tests/model/`.

## What landed (dynamic target)

- `themodel.atz`: abstract data models as pure metadata. A model declares named types (handles) before defining
  them, so types may be mutually recursive; structs have fields with descriptions and refs, unions have variants
  with optional payloads. Refs are objects (`view()` is the union to match) so generators can lower them into the
  code they make. Misuse of the builder API panics, like a definition set's misuse.
- `themodel-dynamic.atz`: the model's data structures on the dynamic target: one definition set with a declared
  record per model struct and a union per model union; `type_of(ref)` maps refs to builtin types (maps box their
  primitive keys and values). `make((graph, variant, payload))` builds union values.
- `model-json-dynamic.atz`: JSON serializers and deserializers generated per declared type over json-dynamic.atz,
  with options for the union shape (`tagged`/`adjacent`), unknown keys, and omitting none fields; complex map keys
  are the compact JSON text of the key; errors are thrown as `error.type` with a code.
- `inarybay.atz`: the schema graph of the Rust crate inarybay, ported from its ports rewrite (924c57b plus the
  working tree of 2026-11-10; the earlier port followed ca871bd8): nodes with ports joined into nets, objects and
  enums bound to model handles, and the analysis every target generator shares. `inarybay-dynamic.atz` generates
  the readers and writers. See "inarybay" below.

## inarybay (ports rewrite)

`inarybay.atz` is three builder files: `inarybay_graph.py` (records, ports and nets, `connect` with the crate's
type rules), `inarybay_nodes.py` (the crate's constructors as functions taking records, returning records of the
node's ports) and `inarybay_plan.py` (the crate's codegen.rs analysis without code emission: a node's dependencies
per pass, the order a scope's nodes run in, which producer of a net wins (`assign_mode`), the scope owning a net,
streams and validation). A generator only emits per-node code and consults the plan, so a later llvm generator
reuses all of it. Differences from the crate, all forced by the language or the model: types are themodel refs
(a serial range's fixed bytes meet a `bytes` field, a bit field the unsigned int carrying it; the field's length
or range is checked when writing), custom code is target functions (calling convention in inarybay_dynamic.py),
errors are structured (`{kind, node, offset}`, the kind a union whose variants carry what each failure knows; text is rendered on demand by `error.text`), a read error's offset is the crate's, and the crate's Rust-code
options (async, simple errors, unbuffered writes, type attributes, imports, `boxed`) have no counterpart.

`inarybay-dynamic.atz` keeps one state record per scope run whose value slots are cells (lists of zero or one
element): a nested scope's state holds a copy of its parent's (records are values), and a value owned by an outer
scope assigned from inside a variant must reach the outer scope, which shared cells do. Writing is the crate's
two phases (values in dependency order, then the serial segments streamed in order), with every nested scope
buffered: the crate's direct streaming and sized-length patching are optimizations giving the same bytes.

Tests: `iby_mirror.py` mirrors the crate's builder API in Python and infers types as the crate does, so the
crate's test schemas are transliterated and the model the crate would generate is derived from them;
`iby_check.py` runs the crate's assertions (round trips, values at paths, write and read errors with node and
offset), its expected log written from the assertions (`inarybay_*_test.expected_text`), not from a run.
`inarybay-unit-*` are the crate's unit tests (misuse panics as failing builds).

## How generation works

A generated function's body is a stage that calls a constant function with the model piece (a handle, ref,
variant, scope or node, lowered as a constant or a key) and the parameters as code values. The constant function
composes code at the caller's compile time: static snippets (`staged_in(stage(... graft(cv) ...))`) with constants
lowered in, sequenced with the target's `seq`; nested bindings are made by snippets whose inner parts are
further constant-function calls evaluated inside the snippet. Records are assembled with `record_value` plus a
cast to the declared type. See the gotchas in `builders/model/*.py` docstrings and the project memory.

Compiler changes made for this (worktree `.work/compiler-model`, branch `themodel`), to review:
- `ExporterRoot.BOOL_DYNAMIC_BOX`: `TypeBoolDynamicBox` was the only boxed primitive without an exporter.
- `eval.str_to_long`, `eval.str_to_ulong`, `eval.str_to_double` (returning the primitive option stores, no
  boxing), `eval.double_to_bits`, `eval.double_from_bits`, `eval.float_to_bits`, `eval.float_from_bits` builtins;
  the builtin scanner maps the generated `OptionStore*` classes to `TypeOptionSpecializedDynamic`, as it maps the
  list stores.
- `ArtifactDataDefSetFunction.exceptionType`: an imported function lost its declared exception type, so calls to
  it were not guarded and its throws escaped every catch ("uncaught throw"). The rule is strict: a body calling a
  function that may throw declares or catches, with no exemption for the compile-error list. The ecosystem's
  module-level definition functions (`func_fn`/`export_fn`/`func_impl`/`gen_fn` on wat, llvm, glsl, js, llvm's
  `coro_fn`, the shared `c_func_impl`, and web-wasm's `module_build`) therefore no longer throw: their errors leave by
  `eval.compile_errors` (`must_v`, `leave_err` in target_mb.py). Cache schema 66 (master's 65 + 1).

## js (2026-11-10)

- `themodel-js.atz`: structs are declared js objects (values are plain objects, `{x: 1.5, y: 2.5}`), unions declared
  tagged unions (`js.tagged_declare`/`tagged_impl`, so they may contain themselves), options the tagged union of
  `some`/`none`, lists `js.array`, bytes js.atz's `uint8array`, ints up to 32 bits `number` and 64-bit `bigint`,
  floats `number`, maps a declared `Map` per map ref (`g.map(ref)`: `new`, `get`/`set`/`has`/`delete`, `entries`
  through `Array.from` as `[k, v]` records). A map keyed by anything but a bool, int, float or string is refused (a
  js Map compares such keys by identity). Test: tests/model/themodel-js-test.att (node).
- `json-js.atz`: json.atz's pull parser and writer as js code (implementations of the object types `JsonParser`,
  `JsonWriter` and `JsonBuf` over `Uint8Array` buffers; text through `TextEncoder`/`TextDecoder`); numbers are
  their text, so 64-bit ints round-trip exactly. Test: tests/json-js/json-js-test.att.
- js.atz additions: `tagged_declare`/`tagged_impl`, `index{object, elem}` (an indexed declared object: `o.at(i)` the
  place `o[i]`), `uint8array`, host forms `h_tagged`, `h_tagged_declare`, `h_tagged_impl`, `h_record_declare`,
  `h_record_impl`, `h_variant`, `h_ctor`; fixes: string literals with non-ASCII text (the escape table was keyed by
  unsigned bytes), bigint constants from their exact text.
- json.atz: bit extraction by shifts and masks and `is_key` by comparison (it relied on integer division, which a
  js number does not do); `write_int` still divides (a js writer writes numbers' own text).
- The model kind `record` is now `struct` (`h.struct(())`).

- model-json is a target-neutral core, `model-json.atz` (the encoding, options, errors and every generator constant
  function), and a layer per target giving it ops (user decision 2026-11-10): `model-json-dynamic.atz` and
  `model-json-js.atz`. A layer's constant ops compose type-dependent code (number text and parsing, lists, bytes,
  maps, options, variants, the parser and writer, `throw`); its run-time ops are functions (text pieces, payload
  text, `cat`, `int_text`). The ops travel as a constant record, the second argument of every core constant
  function (a generated body lowers the layer's record in, each op lowered on its own: a js declaration is a
  lowering wrapper, callable only once lowered itself). The codec holds the layer's graph as a plain object
  (`types.object`), lifted back into the layer's ops as the constant it is. On js, integers parse exactly through
  `BigInt` (a token with a fraction or exponent is a `type` error, as `str_to_long` makes it on dynamic). Test:
  tests/model/model-json-js-test.att (the dynamic test's cases plus 64-bit bounds).

inarybay is being rewritten elsewhere (user, 2026-11-10: the port ignored the `./inarybay` reference); not to be
touched here.

Compiler problems met (worked around in the libraries, not fixed): an ill-typed `if` over constant object types
recursed forever (`TypeObjectConst.typeCastTo` ↔ `DynUtil.consumeThenRestamp`, a stack overflow) instead of
reporting; lifting a declared record value into a stage throws an uncaught `IllegalStateException` ("AspectLift
lookup failed") instead of a compile error.

## Other targets (not done)

The target producers for wasm and llvm and the generators over them are not written. What they need:

- wasm: records as heap records (record-wasm.atz) with owned fields; recursion (`Node{next: option(Node)}`) needs
  a declare/impl split for record-wasm (a destroy function dependency declared before the fields are known, as
  union-wasm's `declare`/`impl` does), which the library lacks; map-wasm refuses keys with destructors (so string
  keys) and offers no iteration; text-wasm parses i32 and f64 only (64-bit integers need number text of their own).
- llvm: no heap record library exists (record-wasm is wasm-only); the collections (vec, option, union, map) exist
  for both.

Decided 2026-11-10: recursive fields are owned heap data; map/set get keys with destructors (owned keys, borrowed
lookups) and iteration; text-wasm gets 64-bit int text; every model type kind has a declare/impl split on every
target.
