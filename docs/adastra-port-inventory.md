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

## The provider protocol relay (user-agreed architecture) and its two open consequences

The Rust crates talk tfplugin gRPC directly (tonic, in-process, mTLS). On this port the protocol stack is the
llvm CLI `exterra` (module `exterra`: go-plugin handshake, h2c, HPACK, gRPC framing, protobuf, msgpack) and
the jvm program drives it as a subprocess over JSON lines. That split was proposed by the user ("Maybe it
should rely on `exterra`? Then it could just use `exec` exterra at compile time to use the provider. In that
case maybe we should make an exterra module too? Can `exec` exec code that we built?" → "Yes to both."). Two
things follow from it that are NOT language differences and are awaiting the user's acceptance:

1. **Serialized requests per provider.** The relay is a blocking single-threaded program (the ecosystem's
   HTTP/2 client is blocking; threads are on an unmerged branch), so it answers one request at a time and the
   jvm side holds a ReentrantLock per session, around configure, and around the host's provider pool
   (Rust: concurrent gRPC calls on one connection, `OnceCell` per provider). Results are identical; only
   overlap differs. Making the relay multiplex would mean a concurrent HTTP/2 client in the relay.
2. **Plaintext handshake (no go-plugin AutoMTLS).** The relay sets no `PLUGIN_CLIENT_CERT`, so go-plugin
   skips mTLS; the connection is a unix socket in a private directory. The relay cannot do TLS itself: the
   ecosystem has no TLS implementation (`code/net` raw sockets, `code/http` plaintext). The JVM does ship TLS,
   but the connection is owned by the relay, so the JVM could only take part as a TLS-terminating proxy:
   generate an ephemeral EC key and a self-signed X.509 certificate as hand-encoded DER (the JDK has no public
   certificate generator), pass its PEM through the relay to the provider's environment, receive the server
   certificate from the handshake line back from the relay, run `SSLEngine` over a `UnixDomainSocketAddress`
   channel pumping bytes between the relay's plaintext socket and the provider, and do the same inside the
   compile-time describe helper. Not done; the one observable difference is go-plugin's info-level log line
   "configuring server automatic mTLS", so `host_log_handlers_receive_classified_provider_output` currently
   asserts a classified debug-level JSON log with fields instead of an info-level entry.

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
| `exterra/src/tests/null_provider.rs` | `adastra_exterra_provider_test` (null 3.2.4 / local 2.5.3 as the Rust lock). Log-handler test: see the relay section. The three `downloads_*` tests: changes 1 and 2. |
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
