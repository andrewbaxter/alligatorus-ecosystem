# adastra port inventory (2026-12-24)

Port of the Rust crates `adastra` 0.1.8 (library + `app` feature), `adastra-macros`, `exterra-adastra`
(exterra/src incl. `migrate`), `exterra-adastra-testgen` and the four `examples/` into one ecosystem project
`code/adastra` on the jvm target. Rust sources: `.work/adastra-src/source`. Readable port sources:
`ecosystem/.scratch/<module>.txt` (one per `code/adastra/<module>.atz`).

Rule: everything is the same as the Rust except (a) the changes the user listed at the start of the port and
(b) changes forced by language differences. Each deviation below names its reason.

## User-requested changes (not deviations)

Quoted from the user's answers at the start of the port (2026-12-23), numbered as in that message:

> "Downloading providers: I'd actually just use the hashicorp/tofu registry url directly, with the hash (open
> url/file/download) - no program. Turning a version into a url and verifying signatures is an external concern
> (although maybe a helper tool would be useful). And why not in the sqlite compile cache, they're just artifacts
> no? 1. JVM. 2. Local only to start. 3. See earlier. 4. Defer, we'll do this later. 5. Ok. 6. Ok."

1. **Provider archives come from imports** ("just use the ... registry url directly, with the hash ... no
   program"). `builtins.open(remote.http(url, sha256))` in the providers modules; the compiler verifies the
   imported bytes against the hash, which is what the Rust lock file's per-platform sha256 did. Consequence:
   `download.rs`, `bin/download.rs` and the `downloads_*` tests in `null_provider.rs` have no port.
2. **No signature verification** ("verifying signatures is an external concern"). The signers file
   (`adastra-signers.json`, PGP key check of `*_SHA256SUMS.sig`) is not ported.
3. **Target: JVM only** ("1. JVM").
4. **State stores: local files only** ("2. Local only to start", answering the question about the GCS/S3 state
   stores). `gcs.rs`, `s3.rs`, `tests/gcs.rs`, `tests/s3.rs` are not ported.
5. **Dynamic codegen at compile time.** `codegen.rs` text emission → `adastra_exterra_describe` (Java helper
   jar run by `exec` at compile time: model JSON incl. docs) + `adastra_exterra_generate` (records and
   functions created in the compiler). Doc comments survive only as the `model`/`docs` data because
   generated functions have no doc slot.
6. **No registration for inline/custom code.** `adastra_inline` / `adastra_custom` bundle the function into
   a relocatable JVM class set stored with the state (`state.types`), loaded by `adastra_bundle`. The bundle
   travels as a jar resource (not a string constant) because of the 64 KB class-constant limit.
7. Credentials manifest dependency tracking: "4. Defer, we'll do this later."
8. IaaS library deps → adastra code: "5. Ok" (later).

## The provider protocol stack (exterra crate) on the JVM

The Rust crates talk tfplugin gRPC directly (tonic, in-process, go-plugin AutoMTLS). An earlier shape of this
port drove an llvm CLI relay over JSON lines, which forced two deviations (one request at a time per provider,
plaintext handshake without mTLS). The user resolved it: "if you just need a binary to avoid the sockets, you
could do both parts of exterra in java (compile time and library)". The exterra crate is now ported natively
to the JVM and used by both the compile-time describe helper and the runtime, so neither deviation remains:

| Rust (`exterra` crate) | Port | Notes |
|---|---|---|
| `provider/mod.rs` spawn + handshake | `adastra_exterra_client` (`spawn`, `handshake`) | same env (`TF_PLUGIN_MAGIC_COOKIE`, `PLUGIN_PROTOCOL_VERSIONS=6,5`, `PLUGIN_CLIENT_CERT`, `PLUGIN_MIN_PORT`/`MAX_PORT`), stdin closed, stdout handshake line (≥6 `|` fields, `unix`/`tcp`, base64 server cert), stderr classified by `classify_log_line` on a daemon thread; same error texts. |
| rcgen self-signed client cert, rustls pinned server cert, ALPN h2 | `adastra_exterra_tls` | EC P-256 key, hand-encoded DER X.509 v3 (the JDK has no public certificate generator), PKCS12 key store + trust store pinning the server DER, `SSLEngine` over a `SocketChannel` (unix or tcp), server name `localhost`. |
| tonic/h2/hpack | `adastra_exterra_h2` | HTTP/2 client: preface, SETTINGS, flow control, HEADERS/CONTINUATION, HPACK decoder with dynamic table and canonical Huffman table, gRPC framing, `grpc-status`/`grpc-message` trailers. |
| prost | `adastra_exterra_pb` | protobuf wire format; field numbers come from the tfplugin5/6 `.proto` files through `proto.field_number` at compile time (`tfplugin.atz`). |
| rmpv | `adastra_exterra_msgpack` | `Value` ↔ msgpack with the Rust forms (sint/uint compact ints, f64, str8/16/32, fixext1 `0` = unknown, ext → unknown, bin → base64). |
| `provider/v5.rs`, `v6.rs`, `v_.rs` | `adastra_exterra_client` (`get_schema`, `configure`, `plan`, `apply`, `read`, `import_`, `read_datasource`, `upgrade`, schema conversion) + `adastra_exterra_session` (`provider_*`, `ensure_configured`, diagnostics) | one connection per in-flight request from a pool (Rust: concurrent calls on one tonic channel); `OnceCell` configure = lock + atomic flag; `Drop` kills the process (`destroyForcibly` + wait). |
| `encoding.rs` | `adastra_exterra_encoding` | |
| `lib.rs` | `adastra_exterra_schema`, `adastra_exterra_session` | block → schemask, Provider ops, ApplyFailed/RequiresReplace texts. |
| `bin/main.rs` (CLI) | — | the compile-time path is the describe helper jar (`provider ARCHIVE NAME TRIM [TYPES_JSON]`) calling the same library. |

The only tests of these modules are end to end (`adastra_exterra_provider_test` against null 3.2.4 / local
2.5.3), which also asserts go-plugin's info-level "configuring server automatic mTLS" line as the Rust test does.

## Type-model review (2026-12-24) — applied

The port's type modeling was reviewed in `docs/adastra-review-2026-12-24.md` and the seven items were applied (see
`docs/adastra-rework-conventions.md` for the resulting API): per-type `some`/`none` unions replace flattened options and
`*_present` flags; tagged unions replace every string discriminator (numbers are `{uint, int, float}`); `ResourceType`,
typed `Resource`, `Expander`, `Store`, the log handler and the exterra `Provider` operations are `java.object`
interfaces; the describe/generate step emits `<Shape>Field` records and typed setters (Rust `Field<T>`); state, loaded
store results and the engine are owned storage (`destructor.local(T).type`) with `ref`/`mut` borrows on signatures and
`readonly.type` on `InstanceView`/`Prior`/the validated graph; the engine runs jobs as java-target coroutines
(virtual-thread frames) on `executor_java` in launch order, and the process-wide scheduler pin is deleted. Earlier
statements in this file that the JVM value model forbids ownership or that the java target has no option type were
wrong (the probe used `destructor.local(T).own` where `.type` belongs; `builtins.types.option` is a dynamic-target type,
the host form is a per-type union).

Remaining documented deviations from Rust in the type model: host collections (`ArrayList`/`LinkedHashMap`) inside
owned records are not borrow-tracked; `readonly.sealed` is not used (sealing is per binding, the port's frozen values
cross function boundaries as readonly views or owned values); `&mut State` inside the engine struct is an explicit
`st: state_mut` parameter because an owned value cannot be moved out of a record field on the JVM.

## Rust → port map

### adastra crate (`src/`)

| Rust | Port | Notes |
|---|---|---|
| `value.rs` | `adastra_value` | Value/Expr/Field/Path/Pattern/Reference/Target/Seg/PatSeg, markers, serde ↔ `*_to_value`/`*_from_value`/`parse`/`text`. serde_json's float text (zmij: fixed notation for decimal exponents -5..=15, otherwise `d.ddde±N`) reproduced in `shortest_float`; schema JSON and inline type ids verified byte-identical against the Rust crate. `IndexMut` → `put` (panics on non-objects; no null autovivification: values are immutable variants). |
| `refs.rs` | `adastra_typed` (`refs_of`, `ref_index`, `ref_key`, `ref_field`) | `Referable` is type-level dispatch; collection refs expose `_get` accessors (see generate). |
| `node.rs` | `adastra_node` | NodeDef/NodeId/TypeId/Edge/EventRef/ChangePolicy/FieldOverride/Inline; `def_new` (expr) + `def_new_field` (copies a Field's overrides). `Inline` carries an optional `bundle` (change 3). NodeId segments joined by `\u0000` internally (a segment cannot contain NUL). |
| `graph.rs` | `adastra_node` (`graph_*`, `validate_within`) | builders are mutating functions. |
| `apply/engine.rs`, `ready.rs`, `resolve.rs`, `mod.rs`, `diff.rs` | `adastra_engine`, `adastra_report` | Futures → coroutines (`java.coroutine_declare`, virtual-thread frames) spawned on an `executor_java` set and resumed in launch order like `FuturesUnordered` on one task; Rust's IO awaits are `executor.run_io(ctx.io, …)` calls (the call runs on its own virtual thread while the job yields); `parallelism` bounds in-flight jobs. `Outcome::store` → `outcome_store`/`refresh_outcome_store`. |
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
| `runtime.rs` | `adastra_exterra` (+ `adastra_exterra_session` for the exterra-crate Provider) | Host, ExterraType, ops, logged decorator, register_all/register_generated, adopt helpers. The exterra crate itself is ported in the modules listed in the protocol-stack section above. The host keeps a lock around its provider pool only (Rust: `Mutex<HashMap>`). |
| `schema.rs` | `adastra_exterra_schema` | sources, maskoids, trim, hashing, `schema()`; plus the exterra crate's schemask/cty code. |
| `codegen.rs` | `adastra_exterra_describe` (names, trim, model) + `adastra_exterra_generate` | naming identical (`camel`/`snake`/`ident` with the Rust keyword list, `Build<N>`, `<N>Input`, `<N>Ref`, setters, `_after`…`_add`, refs `_of`/`_base`/`_field`/`_<ident>`); list/map refs are `<ref>_<ident>` (base) + `<ref>_<ident>_get(ref, at)` instead of `ListRef<T>`/`MapRef<T>` generic types. |
| `generate.rs`, `lib.rs::generate` | `gen.trim`, `gen.describe`, `gen.generate`, `gen.generate_fixtures`, `gen.describe_fixtures` | provider id must be an identifier (checked in the describe helper). |
| `fetch.rs` | `adastra_exterra_describe` (archive extraction, describe), `adastra_exterra_migrate.platform` | download: changes 1 and 2. |
| `download.rs`, `bin/download.rs` | — | changes 1 and 2. |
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
| `adastra-lock.json`, `adastra-signers.json` (google 8.12.0) | `adastra_example_providers` (releases.hashicorp.com URL + the lock's linux_amd64 sha256; changes 1 and 2) |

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
| `tests/gcs.rs`, `tests/s3.rs` | — (change 4) |
| `exterra/src/tests/schema.rs` | `adastra_exterra_schema_test` + `adastra_exterra_schema_fail_*` (build failures; error texts are not asserted by rule) |
| `exterra/src/tests/runtime_errors.rs` | `adastra_exterra_errors_test` |
| `exterra/src/tests/null_provider.rs` | `adastra_exterra_provider_test` (null 3.2.4 / local 2.5.3 as the Rust lock). Log-handler test asserts the info-level line like Rust. The three `downloads_*` tests: changes 1 and 2. |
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
