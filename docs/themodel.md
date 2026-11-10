# themodel, model-json, inarybay

Started 2026-11-09. Builders in `builders/model/`, modules in `code/model/`, tests in `tests/model/`.

## What landed (dynamic target)

- `themodel.atz`: abstract data models as pure metadata. A model declares named types (handles) before defining
  them, so types may be mutually recursive; records have fields with descriptions and refs, unions have variants
  with optional payloads. Refs are objects (`view()` is the union to match) so generators can lower them into the
  code they make. Misuse of the builder API panics, like a definition set's misuse.
- `themodel-dynamic.atz`: the model's data structures on the dynamic target: one definition set with a declared
  record per model record and a union per model union; `type_of(ref)` maps refs to builtin types (maps box their
  primitive keys and values). `make((graph, variant, payload))` builds union values.
- `model-json-dynamic.atz`: JSON serializers and deserializers generated per declared type over json-dynamic.atz,
  with options for the union shape (`tagged`/`adjacent`), unknown keys, and omitting none fields; complex map keys
  are the compact JSON text of the key; errors are thrown as `error.type` with a code.
- `inarybay.atz`: the schema graph of the Rust crate inarybay (pinned at ca871bd8), objects and enums bound to
  model handles. `inarybay-dynamic.atz` generates the readers and writers; every case of the crate's test suite
  round-trips byte-exact (see `tests/model/inarybay-dynamic-test.expected`).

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

## Other targets (not done)

The target producers for wasm, llvm and js and the generators over them are not written. What they need:

- wasm: records as heap records (record-wasm.atz) with owned fields; recursion (`Node{next: option(Node)}`) needs
  a declare/impl split for record-wasm (a destroy function dependency declared before the fields are known, as
  union-wasm's `declare`/`impl` does), which the library lacks; map-wasm refuses keys with destructors (so string
  keys) and offers no iteration; text-wasm parses i32 and f64 only (64-bit integers need number text of their own).
- llvm: no heap record library exists (record-wasm is wasm-only); the collections (vec, option, union, map) exist
  for both.
- js: `js.record` for records, `js.tagged` for unions and options, `js.array` for lists, a declared `Map` object for
  maps, number/bigint by width; JSON through `JSON.parse` into `any` with typed checks, or json.atz over strings.

The open design question is how recursive and owned model data should look on the native targets (owned boxes
through declared records, or raw pointers), and how maps keyed by strings should be represented there.
