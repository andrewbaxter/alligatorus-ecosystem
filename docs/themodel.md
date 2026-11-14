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

## llvm (2026-11-12)

- `themodel-llvm.atz`: `build(model)` is a constant function (types are made in the caller's context): structs are
  declared llvm records (`h_record_declare`, then `h_record_impl` by field name), unions declared unions
  (`union.declare` over the variant names, then `union.impl`), every type declared first and each implemented after
  the types it holds by value. Refs: `i1`, `i8`..`i64`/`u8`..`u64`, `f32`/`f64`, strings and bytes the owned byte vec
  (text as UTF-8), lists owned vecs, options option-llvm's, maps map-llvm's (keys need hash and eq; the byte vec has
  no hash, so strings cannot key a map), named the declared type or its box (below). The graph caches every type by
  ref text (named refs included); `type_of`/`list_of`/`option_of`/`map_of` make new ones for generators (failing
  host functions taking the caller's `xx`). Test: tests/model/themodel-llvm-test.att.
- Recursion (2026-11-14, the 2026-11-10 decision: recursive fields are owned heap data): a type reached again while
  it is being implemented is *boxed*: every named ref to it (`type_of`: fields, payloads, option/list/map elements)
  is its box, an owned pointer (destructor.atz over `ptr(T)`, the pointee the type's memory form: the record, or a
  union's declared view) to a heap block holding one value; the owner's drop takes the value out (`values.elem_take`,
  so its own drop runs) and frees the block (libc). The box's destroy is a dependency declared when the box is first
  needed (mid-implementation) and given its body when the type is implemented. Which type of a cycle is boxed follows
  declaration order (the first implemented is the one reached while busy): `Node{next: option(Node)}` boxes `Node`;
  `A{b: option(B)}`, `B{a: option(A)}` boxes `A` alone. `g.type(h)` stays the type itself; `g.boxed(h)` says whether
  it is boxed, `g.box(h)` its `boxinfo` (`type`, `own`, `ref`, `mut`, `raw` = `ptr(T)`: `b.at(0).field`);
  `box((g, h, value))` is the constant function moving a value into a fresh block (an owned box; a compile error for a
  type held by value). No pre-pass decides boxing: the busy check in `implement` does, and `type_of(named)` asks the
  graph after implementing, so every occurrence of a named ref agrees.
- Zero-field structs: a declared record with no fields (`{}`, size 0). llvm-ir refuses a record literal cast to it
  ("an empty composite has no llvm value"), so its value is `values.zero(g.type(h))` (the aggregate's
  `zeroinitializer`); no stand-in type, so each such type keeps its identity.
- `typeof(x)` is exported as on dynamic (the same target-neutral constant function, `cve_type` of the argument).
- Compiler: a `match` case's (and the fallback's) value now leaves through the target's `return` hook before the
  case's payload binding drops: a case yielding a field read of its payload (`pp.points.len`) was read after the
  payload's drop freed it.

### inarybay-llvm (design)

`inarybay-llvm.atz` generates readers and writers for llvm from an inarybay.atz schema over a themodel-llvm graph,
consulting inarybay.atz's plan as the dynamic generator does; the per-node code is its own.

- One llvm function per top-level scope and pass (`read_<prefix>`, `write_<prefix>`) and per procedure; nested scopes
  (variants, options, sized, captured and positioned regions, array elements) are inline blocks of their function.
- Values: every slot of a scope (a net it owns, a serial node's segment, a custom node's write result) is a local
  binding named by the slot's unique key, declared when the scope's block opens (an option of the value's type,
  scalars included), so every node of the scope and of the scopes inside it reaches it by name; the snippets a
  node's code is made of see the bindings of the blocks around them, as the dynamic generator's nested states do.
- Reading: the bytes are a borrowed byte vec; the position and the end of the current region are locals; a value is
  stored when produced and taken (moved out of its slot) by the one structure that holds it (an object's field, a
  scope's root, a variant's payload, a list's element, an option's value); every other node reads it borrowed.
- Writing: the value is a borrow parameter; what a scope's structure yields (an object's fields, a variant's payload,
  an option's value, a list's element, a passed-through region element) is an expression over the borrow, not a
  stored copy; what nodes compute (custom results, lengths, tags, presence, captured bytes) is stored. Segments are
  owned byte vecs (a fixed range's zeroed to its length, written in place by its sub-ports), streamed in order after
  the value phase, nested scopes into buffers of their own, as on the dynamic target.
- Errors: llvm exceptions (`fn_throws`), the error a plain record `{kind, node, offset}`: `kind` the dynamic
  generator's union of failures with int payloads, `node` the node's id as a C string, `offset` -1 for a write
  error.
