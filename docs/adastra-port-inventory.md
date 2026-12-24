# adastra port inventory (2026-12-24)

Port of the Rust crates `adastra` 0.1.8 (library + `app` feature), `adastra-macros`, `exterra-adastra`
(exterra/src incl. `migrate`), `exterra-adastra-testgen` and the four `examples/` into one ecosystem project
`code/adastra` on the jvm target. Rust sources: `.work/adastra-src/source`. Readable port sources:
`ecosystem/.scratch/<module>.txt` (one per `code/adastra/<module>.atz`).

Rule: everything is the same as the Rust except (a) the changes the user listed at the start of the port and
(b) changes forced by language differences. Each deviation below names its reason.

## User-requested changes (not deviations)

1. **Provider archives come from imports.** `builtins.open(remote.http(url, sha256))` in the providers
   modules (`adastra_exterra_providers`, `adastra_example_providers`); no downloader, no lock/signers files,
   no `exterra-adastra-download`. Consequence: `download.rs`, `bin/download.rs`, the signer/lock checks in
   `null_provider.rs` (3 tests) and `fetch::platform` selection of the archive have no port; `migrate`'s
   generated `providers.atz` carries a URL placeholder instead of a download command list.
2. **Dynamic codegen at compile time.** `codegen.rs` text emission → `adastra_exterra_describe` (Java helper
   jar run by `exec` at compile time: model JSON incl. docs) + `adastra_exterra_generate` (records and
   functions created in the compiler). Doc comments survive only as the `model`/`docs` data because
   generated functions have no doc slot.
3. **No registration for inline/custom code.** `adastra_inline` / `adastra_custom` bundle the function into
   a relocatable JVM class set stored with the state (`state.types`), loaded by `adastra_bundle`. The bundle
   travels as a jar resource (not a string constant) because of the 64 KB class-constant limit.
4. Credentials manifest dependency tracking: deferred by the user.
5. IaaS library deps → adastra code: later.
6. State stores: local files only (`store.rs`); `gcs.rs`/`s3.rs` and `tests/gcs.rs`/`tests/s3.rs` not ported.

## Rust → port map

### adastra crate (`src/`)

| Rust | Port | Notes |
|---|---|---|
| `value.rs` | `adastra_value` | Value/Expr/Field/Path/Pattern/Reference/Target/Seg/PatSeg, markers, serde ↔ `*_to_value`/`*_from_value`/`parse`/`text`. serde_json's float text (zmij: fixed notation for decimal exponents -5..=15, otherwise `d.ddde±N`) reproduced in `shortest_float`; schema JSON and inline type ids verified byte-identical against the Rust crate. `IndexMut` → `put` (panics on non-objects; no null autovivification: values are immutable variants). |
| `refs.rs` | `adastra_typed` (`refs_of`, `ref_index`, `ref_key`, `ref_field`) | `Referable` is type-level dispatch; collection refs expose `_get` accessors (see generate). |
| `node.rs` | `adastra_node` | NodeDef/NodeId/TypeId/Edge/EventRef/ChangePolicy/FieldOverride/Inline; `def_new` (expr) + `def_new_field` (copies a Field's overrides). `Inline` carries an optional `bundle` (change 3). NodeId segments joined by `\u0000` internally (a segment cannot contain NUL). |
| `graph.rs` | `adastra_node` (`graph_*`, `validate_within`) | builders are mutating functions. |
| `apply/engine.rs`, `ready.rs`, `resolve.rs`, `mod.rs`, `diff.rs` | `adastra_engine`, `adastra_report` | Futures → jobs on a virtual-thread executor pinned to one carrier (`jdk.virtualThreadScheduler.parallelism=1`) so synchronous operations complete in launch order like `FuturesUnordered` on one task; `parallelism` bounds in-flight jobs. `Outcome::store` → `outcome_store`/`refresh_outcome_store`. |
| `error.rs` | `adastra_node` (`apply_error_type` kinds), `adastra_resource` (`op_error_type`) | texts identical. |
| `state.rs` | `adastra_state` | STATE_VERSION 4, strict decoding (`need_*`), `types` map (change 3). |
| `store.rs` | `adastra_store` | file store, lock, revision, conflict texts. |
| `fixup.rs` | `adastra_fixup` | import/import_with. |
| `sanitize.rs` | `adastra_sanitize` | |
| `render.rs` | `adastra_render` | ansi/markdown/plain. |
| `observe.rs` | `adastra_observe` | events, Log/Collect, stderr format; `is_terminal` via `/proc/self/fd` (Linux). |
| `typed.rs` | `adastra_typed` | shapes replace serde structs: `shape_check` (validation) + `shape_normalize` (canonical form, as serde round-trip) in decode/encode; `unless_dry` in `adastra_resource`. |
| `expand.rs` | `adastra_typed` (`typed_expander`, `register_expander`) | |
| `inline.rs` | `adastra_typed` (`inline_node`, `adastra:inline:<sha256 of the serialized schema>`) + `adastra_inline` (bundled form, change 3) | |
| `resource.rs` | `adastra_resource`, `adastra_node` (Schema) | trait objects → records of function values. |
| `app.rs` | `adastra_app` | aargvark CLI parsing → hand-written `parse_command` (no jvm aargvark); usage texts are the port's. |
| `redact-env` feature | `adastra_config.redact_env` const (default false) with the three branches in `adastra_typed` | compile-time feature → const module. |

### adastra-macros (`macros/`)

`record!`, `resource!`, `inline!` generate Rust structs/impls. The port has no macros: `resource!` →
`custom.register({registry, typed: {...}})` with explicit shapes (`adastra_custom`, bundled per change 3);
`inline!` → `inline.node({graph, id, descriptor, args, outputs, f})` (`adastra_inline`); `record!` → shapes
(`typed.shape_record`) and `node.record_*` field builders.

### exterra-adastra (`exterra/src/`)

| Rust | Port | Notes |
|---|---|---|
| `runtime.rs` | `adastra_exterra` (+ `adastra_exterra_session` for the relay client) | Host, ExterraType, ops, logged decorator, register_all/register_generated, adopt helpers. The tfplugin gRPC stack is not reimplemented on the jvm: the llvm CLI `exterra` (module `exterra`) relays requests as JSON lines over a pipe. Consequences: one request at a time per session (ReentrantLock per session, configure and provider pool; Rust used concurrent gRPC calls and a `OnceCell` per provider), plaintext go-plugin handshake (no mTLS), so go-plugin's only info-level log line is never emitted (see tests). |
| `schema.rs` | `adastra_exterra_schema` | sources, maskoids, trim, hashing, `schema()`; plus the exterra crate's schemask/cty code. |
| `codegen.rs` | `adastra_exterra_describe` (names, trim, model) + `adastra_exterra_generate` | naming identical (`camel`/`snake`/`ident` with the Rust keyword list, `Build<N>`, `<N>Input`, `<N>Ref`, setters, `_after`…`_add`, refs `_of`/`_base`/`_field`/`_<ident>`); list/map refs are `<ref>_<ident>` (base) + `<ref>_<ident>_get(ref, at)` instead of `ListRef<T>`/`MapRef<T>` generic types. |
| `generate.rs`, `lib.rs::generate` | `gen.trim`, `gen.describe`, `gen.generate`, `gen.generate_fixtures`, `gen.describe_fixtures` | provider id must be an identifier (checked in the describe helper). |
| `fetch.rs` | `adastra_exterra_describe` (archive extraction, describe), `adastra_exterra_migrate.platform` | download: change 1. |
| `download.rs`, `bin/download.rs` | — | change 1. |
| `migrate.rs` | `adastra_exterra` (adopt, read_state, traversal, Address), `adastra_exterra_migrate` (found, providers, lock_versions, render, emit, generate, cli), `adastra_atz` (AST builders), `adastra_migrated` (runtime helpers of generated graphs) | emits `graph.atz` + `providers.atz` (change 1, 2). |
| `bin/migrate.rs` | `adastra_exterra_migrate.main` (`TERRAFORM_DIR OUT_DIR ADASTRA_DIR`) | |
| `testgen/` | `code/adastra/migrated_test/{graph,providers}.atz` golden + `adastra_exterra_migrated_test` | |

### examples (`examples/`)

| Rust | Port |
|---|---|
| `cloud-run-hello` | `adastra_example_cloud_run_hello` (+ `_test` = its `#[cfg(test)]`) |
| `flatcar-https` | `adastra_example_flatcar_https` (+ `_test`) |
| `nat-gateways` | `adastra_example_nat_gateways` (+ `_test`) |
| `nixos-image` | `adastra_example_nixos_image` (+ `_test`; NixImage via `custom.register`, URL via `inline.node`) |
| `adastra-lock.json` (google 8.12.0) | `adastra_example_providers` (releases.hashicorp.com URL + the lock's linux_amd64 sha256) |

Shared helpers: `adastra_example_kit` (field literals, mock registration, `exec`, CLI entry); `java_console.app_of_main` builds a program from its `main` function (replaces the per-module `module.run` boilerplate everywhere). The examples build their programs (`app`) against the real google
provider schema at compile time; running them needs GCP credentials and is not part of the tests.

## Tests

| Rust | Port |
|---|---|
| `tests/app.rs` | `adastra_app_test` |
| `tests/operations.rs` | `adastra_operations_test` (+ `adastra_node_panic_test` for the `should_panic` test) |
| `tests/patterns.rs` | `adastra_patterns_test` (the `redact-env` branch of the env test is not run: non-default build) |
| `tests/render.rs` | `adastra_render_test` |
| `tests/revisions.rs` | `adastra_revisions_test` (same 3 s scheduling budget) |
| `tests/typed.rs` | `adastra_typed_test` |
| `tests/common/mod.rs` | `adastra_test_kit` |
| `tests/gcs.rs`, `tests/s3.rs` | — (change 6) |
| `exterra/src/tests/schema.rs` | `adastra_exterra_schema_test` + `adastra_exterra_schema_fail_*` (build failures; error texts are not asserted by rule) |
| `exterra/src/tests/runtime_errors.rs` | `adastra_exterra_errors_test` |
| `exterra/src/tests/null_provider.rs` | `adastra_exterra_provider_test` (null 3.2.4 / local 2.5.3 as the Rust lock). The log-handler test asserts debug-level classified JSON logs with fields instead of an info-level line: without mTLS go-plugin emits no info line (relay deviation above). The three `downloads_*` tests: change 1. |
| `exterra/src/tests/migrate.rs` | `adastra_exterra_migrate_test` |
| `exterra/testgen/tests/generated.rs` | `adastra_exterra_gen_test`, `adastra_exterra_migrated_test` |
| examples' `#[cfg(test)]` | `adastra_example_*_test` |

Rust tests that assert generated Rust source text (`codegen_escapes_keywords…`, migrate `has(code, …)`)
assert the generated names / AST tokens instead; the migrate golden module pins the exact output.

## Known residual differences (language-forced, documented)

- Debug-formatted texts (`{:?}`) are approximated (`outcome_debug_text`, `debug_quote`).
- `value.put` cannot autovivify a null into an object (immutable variants); it panics like Rust does for
  other non-objects.
- String ordering is UTF-16 code-unit order (Java) instead of byte order; a NodeId segment cannot contain NUL.
- `took` durations round half-up at tenths where Rust's `{:.1}` rounds the exact binary value.
- `is_terminal` is Linux-only.
