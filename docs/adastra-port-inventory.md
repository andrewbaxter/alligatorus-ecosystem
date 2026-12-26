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
   `download.rs`, `bin/download.rs` and the `downloads_*` tests in `null_provider.rs` have no port. The imported
   archives are pinned to `linux_amd64` (`resources.embedded_platform`): `resources.platform()` reports
   `<os>_<arch>` (unsupported OS/arch texts from `fetch.rs`) and `resources.platform_check(id)` refuses to
   materialize an embedded provider on any other host (`materialize` calls it first).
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
| tonic/h2/hpack | `adastra_exterra_h2` | HTTP/2 client: preface, SETTINGS, flow control, HEADERS/CONTINUATION, HPACK decoder with dynamic table and canonical Huffman table, gRPC framing, `grpc-status`/`grpc-message` trailers (`grpc-message` percent-decoded as tonic does). The byte IO is the `h2.io_type` interface (`read_exact`, `write`, `close`), implemented over `tls.stream_type` and by scripted fakes in the tests. |
| prost | `adastra_exterra_pb` | protobuf wire format (prost semantics: last-wins scalars, merged repeated embedded messages, group skipping, tag validation, strict UTF-8 strings). Field numbers come from the tfplugin5/6 `.proto` descriptors through `proto.field_number` at compile time (`tfplugin.atz`), one constant per protocol (`n5_*`/`n6_*`), including the synthetic map-entry messages (`…ResourceSchemasEntry.key`/`value`). |
| rmpv | `adastra_exterra_msgpack` | `Value` ↔ msgpack with the Rust forms (sint/uint compact ints, f64, str8/16/32, fixext1 `0` = unknown, ext → unknown, bin → base64). |
| `provider/v5.rs`, `v6.rs`, `v_.rs` | `adastra_exterra_client` (`get_schema`, `configure`, `plan`, `apply`, `read`, `import_`, `read_datasource`, `upgrade`, schema conversion) + `adastra_exterra_session` (`provider_*`, `ensure_configured`, diagnostics) | one multiplexed HTTP/2 connection per provider with a daemon reader thread and per-call mailboxes; the connection is opened lazily and reopened on the next call after it dies (Rust: one tonic channel); `OnceCell` configure = lock + atomic flag; Rust's `Drop` (kill + wait) is `session.provider_close` (client close, `destroyForcibly`, `waitFor`), which the owned host runs for every provider it started when its last holder drops (see `runtime.rs` below); a closed client fails every later call with "provider closed". |
| `encoding.rs` | `adastra_exterra_encoding` | |
| `lib.rs` | `adastra_exterra_schema`, `adastra_exterra_session` | block → schemask, Provider ops, ApplyFailed/RequiresReplace texts. |
| `bin/main.rs` (CLI) | — | the compile-time path is the describe helper jar (`provider ARCHIVE NAME TRIM [TYPES_JSON]`) calling the same library. |

Unit tests: `adastra_exterra_hpack_test`, `adastra_exterra_h2_test` (scripted `io_type` fakes), `adastra_exterra_pb_test`,
`adastra_exterra_msgpack_test`, `adastra_exterra_encoding_test`, `adastra_exterra_host_test` (provider processes are
gone after the host is dropped, Rust `test_provider_process_exits_on_drop`). End to end: `adastra_exterra_provider_test`
against null 3.2.4 / local 2.5.3, which also asserts go-plugin's info-level "configuring server automatic mTLS" line
as the Rust test does.

## Type-model review (2026-12-24) — applied

The port's type modeling was reviewed in `docs/adastra-review-2026-12-24.md` and the seven items were applied (see
`docs/adastra-rework-conventions.md` for the resulting API): per-type `some`/`none` unions replace flattened options and
`*_present` flags; tagged unions replace every string discriminator (numbers are `{uint, int, float}`; exterra maskoids
are the `ExterraMaskoid` union; the exterra provider protocol is a `{v5, v6}` union like Rust's `ProviderInner` enum);
`ResourceType` (`AdastraDynResourceType`), typed `Resource` (`AdastraResource`), `Expander`, `StateStore`
(`store.store_type`, `AdastraStateStore`), `Checkpoint`, the log handlers and the host's closer are `java.object`
interfaces; the describe/generate step emits `<Shape>Field` records and typed setters (Rust `Field<T>`); state, loaded
store results, the engine, the engine outcome and the exterra host are owned storage (`destructor.local(T).type`,
`destructor_sys.type` for the host) with `ref`/`mut` borrows on signatures (`mut` where Rust takes `&mut`) and
`readonly.type` on `InstanceView`/`Prior`/the validated graph; the engine runs jobs as java-target coroutines
(virtual-thread frames) on `executor_java` in launch order, without a process-wide scheduler setting. Rust `async`
is the `java.suspending` effect, function for function (conventions item 13): the async API takes the runtime as an
explicit `io` parameter (`engine.apply(io, …)`, `fixup.import_(io, …)`, `exterra.register_generated(io, …)`, generated
`register(io, …)`), and `executor.block_on_of` with `io_direct()` appears only at program roots (Rust `block_on`/`#[tokio::main]`/`#[tokio::test]`): the app's `main_code` and
saver thread, the example mains, the describe and migrate helper mains, a custom bundle's `entry`, and the test entry
points (`t.run_test`, `ex.run_test`, local `block_test`s, test threads standing in for `tokio::spawn`). The JVM value
model does not forbid ownership, and the java target's option form is a per-type union (`builtins.types.option` is a
dynamic-target type).

Remaining documented deviations from Rust in the type model: host collections (`ArrayList`/`LinkedHashMap`) inside
owned records are not borrow-tracked; `readonly.sealed` is not used (sealing is per binding, the port's frozen values
cross function boundaries as readonly views or owned values). The engine outcome has Rust's shape
(`Outcome { error, report, state }`, split with the owned `into_parts()`); `*into = state` (`Outcome::store`) is
`state.state_assign`, whose body is `into := state.move()` through the `mut` borrow (Rust's whole-value replace: the
old owned fields are dropped, the new value is moved in).

## Rust → port map

### adastra crate (`src/`)

| Rust | Port | Notes |
|---|---|---|
| `value.rs` | `adastra_value` | Value/Expr/Field/Path/Pattern/Reference/Target/Seg/PatSeg, markers, serde ↔ `*_to_value`/`*_from_value`/`parse`/`text`. serde_json's float text (zmij: fixed notation for decimal exponents -5..=15, otherwise `d.ddde±N`) reproduced in `shortest_float`; schema JSON and inline type ids verified byte-identical against the Rust crate. `IndexMut` → `put` (sets one key; panics on every non-object, including null, see Known residual differences). Text ordering (`compare_text`, map keys) is code-point order (= Rust's UTF-8 byte order; `compare_text` ranks surrogate code units above the BMP). |
| `refs.rs` | `adastra_typed` (`refs_of`, `ref_index`, `ref_key`, `ref_field`) | `Referable` is type-level dispatch: each generated record has `<record>_ref_of`/`_ref_<key>`/`_ref_field`/`_ref_base` (e.g. `bucket_outputs_ref_of`); collection members are reached with `_ref_<key>_get(ref, index|key)` (generated providers: per-level `<Camel>Ref` getters, see `codegen.rs`). |
| `node.rs` | `adastra_node` | NodeDef/NodeId/TypeId/Edge/EventRef/ChangePolicy/FieldOverride/Inline; `def_new` (expr) + `def_new_field` (copies a Field's overrides). `Inline` carries an optional `bundle` (change 3). NodeId is a host `java.util.List` of segments (`nid_type`; equality `nid_same`, order `nid_compare`, text joined with `/`, sorted maps via `nid_map_new`). |
| `graph.rs` | `adastra_node` (`graph_*`, `validate_within`) | builders are mutating functions. |
| `apply/engine.rs`, `ready.rs`, `resolve.rs`, `mod.rs`, `diff.rs` | `adastra_engine`, `adastra_report` | Futures → coroutines (`java.coroutine_declare`, virtual-thread frames) spawned on an `executor_java` set and resumed in launch order like `FuturesUnordered` on one task; Rust's IO awaits are `executor.run_io_of({type})` calls on `ctx.io` (the call runs on its own virtual thread while the job yields); a panicking operation becomes a failed "operation panicked" through `executor.catch_unwind_of` (Rust `catch_unwind` in `run_job`); `parallelism` bounds in-flight jobs. `Outcome { error, report, state }` → owned `outcome_owned`/`refresh_outcome_owned` returned by `apply_with`/`refresh_with` (state taken by value); `Outcome::into_parts` → `outcome_into_parts`/`refresh_outcome_into_parts`, `Outcome::store` → `outcome_store`/`refresh_outcome_store`. |
| `error.rs` | `adastra_node` (`apply_error_type` kinds), `adastra_resource` (`op_error_type`) | Display texts as Rust (`node.apply_error_text`, `resource.op_error_text`); the remaining text differences are listed under Known residual differences. |
| `state.rs` | `adastra_state` | STATE_VERSION 4, `types` map (change 3). Decoding is typed like serde: every field is read with its type (`node.need`/`need_string`/`need_long`/…, `nid_parse`), a missing or mistyped field is `Corrupt` with serde's wording (``missing field `x` ``, `invalid type: …, expected …`), `None` fields are options. `std::mem::take` → `state_take`, `*into = state` → `state_assign` (field-wise, see above), `State::clone` → `state_copy` (structural). |
| `store.rs` | `adastra_store` | `StateStore` → `store.store_type` (`java.object` `AdastraStateStore`: `load`/`lock`/`save`/`unlock`, all throwing `store_error_type`); `FileStore` → `file_store_new(path)` (an implementation of it): lock, revision, conflict texts. |
| `fixup.rs` | `adastra_fixup` | import/import_with. |
| `sanitize.rs` | `adastra_sanitize` | |
| `render.rs` | `adastra_render` | ansi/markdown/plain. |
| `observe.rs` | `adastra_observe` | events, Log/Collect, stderr format; `is_terminal` via `/proc/self/fd` (Linux). |
| `typed.rs` | `adastra_typed` | Typed resources are typed at compile time: `typed.resource({prefix, fn_prefix, name, snake, type_id, inputs, outputs, state?, delete_params?, records?})` and `typed.records({…})` are const functions that generate the records, `Build<N>`, setters, `<Shape>Field` records, ref accessors, shapes and the `<N>Resource` interface + bridge (implement it with `java.implementation_declare`/`implementation_method`, register with `<n>_typed`). Field types `typed.t_string/t_bool/t_float/t_null/t_any`, integer widths `t_i8`…`t_u64`, `t_option/t_list/t_set/t_map/t_tuple/t_record`; flags (`replace`, …) and `skip_none` per field; records may recurse through option/list/set/map (direct self-containment, also through tuples, and flags under a recursion are compile errors). At runtime the shapes do serde's work: `shape_check` (validation, serde's texts) + `shape_normalize` (canonical form, as a serde round trip). `unless_dry` is in `adastra_resource` and behaves as Rust's (`unknown` when dry, else the literal; the result is the untyped `node.field_type`). |
| `expand.rs` | `adastra_typed` (`typed_expander`, `register_expander`) | |
| `inline.rs` | `adastra_typed` (`inline_node`, `adastra:inline:<sha256 of the serialized schema>`) + `adastra_inline` (`inline.outputs`, `inline.node`; bundled form, change 3) | |
| `resource.rs` | `adastra_resource`, `adastra_node` (Schema) | trait objects → `java.object` interfaces (`resource.resource_type` = `AdastraDynResourceType`, `resource.expander_type`); Rust default methods → shared functions (`default_plan`, `default_refresh`, `default_fetch`, `default_import`). |
| `app.rs` | `adastra_app` (CLI syntax `adastra_app_cli`) | `Command`/`Output`/`RenderDiffArgs`/`Format` are a themodel model (`adastra_app_cli`: a root struct `adastra {command}` around the `command` union, since `derive` needs a struct root) derived by aargvark (`ag.derive`), `break_help` on the root (`#[vark(break_help)]`), subcommand token `render-diff` for the `render_diff` variant; the java types and constructors (`command_type`, `format_*`, `output_type`, ...) come from its `themodel_java` graph, and `command_vark` is aargvark_java's `main` (the crate's `vark::<Command>()`). Help (`-h`/`--help`) on stdout, exit 0; a parse error reported on stderr, exit 1, both aargvark's texts; `AARGVARK_COMPLETE` completes. Failed run: the error on stderr, exit 1; success: exit 0. Ctrl-C (Rust: `tokio::signal::ctrl_c` sets `cancel`): one shutdown hook per locked run plus a `CountDownLatch`; the hook prints "interrupted; finishing the operations in progress, then saving the state", sets `cancel` and waits for the latch, which is counted down only after the final save and the unlock. The exit code is decided by the run: `main` and the hook race for one `AtomicBoolean` claim. When `main` wins (no signal before the code was decided) it exits as usual (`System.exit(code)` for a failure, return for success). When the hook wins it waits for the run's latch and then for a second latch that `main` counts down after storing the decided code (also on a panic, code 1), and calls `Runtime.halt(code)` itself, so the JVM never finishes the shutdown with the signal status (130); `main` only hands the code over. A Ctrl-C after the run finished therefore also exits with the run's code (Rust's tokio handler keeps SIGINT from killing the process). Library `app.run` callers have no exit to decide: their hook only cancels and waits for the save. `main`/`main_code` borrow the registry (`resource.registry_ref`, Rust `main(.., &registry)`) and pass the borrow straight through `executor.block_on_of` to the suspending run. Tested by `adastra_app_test`, which sends SIGINT to a child process running the app. |
| `redact-env` feature | `adastra_config.redact_env` const (default false) with the three branches in `adastra_typed` | compile-time feature → const module. |

### adastra-macros (`macros/`)

`#[record]`, `resource!`, `inline!` generate Rust structs/impls. The port's equivalents are const functions that
generate typed records and functions at compile time: `resource!` → `typed.resource({...})` (see `typed.rs`; generated
inputs/outputs/state/delete-params records with int widths, sets, options, `skip_none` and recursion, typed setters and
refs, the `<N>Resource` interface); a bundled custom resource (change 6) registers the implementation with
`custom.register({registry, typed: {...}})` (`adastra_custom`); `#[record]` → `typed.records({prefix, fn_prefix,
records})`; `inline!` → `inline.outputs({prefix, fn_prefix, name, snake, outputs})` (generates the `<Name>Outputs`
record family through `typed.records`; output flags other than `expiring`/`sensitive` are the compile error "this flag is
not allowed on inline outputs") + `inline.node({graph, id, descriptor, args, shape, refs_of, f})` (`adastra_inline`).

### exterra-adastra (`exterra/src/`)

| Rust | Port | Notes |
|---|---|---|
| `runtime.rs` | `adastra_exterra` (+ `adastra_exterra_session` for the exterra-crate Provider) | Host, ExterraType, ops, logged decorator, register_all/register_generated, adopt helpers. The exterra crate itself is ported in the modules listed in the protocol-stack section above. The host keeps a lock around its provider pool only (Rust: `Mutex<HashMap>`). `Arc<Host>` is `shared_java` over the owned host: `host_new`/`host_new_with_log` return `host_arc` (`shared.type(host_owned)`, `host_ref` its borrow); `host_owned` is a destructor over `{closer, pool}` that closes every provider process (client close + destroyForcibly + waitFor) when it drops, i.e. when the LAST holder drops (Rust `Provider::drop` kill+wait). Each exterra resource type (`ExterraType.host: Arc<Host>`) holds its own counted clone of the host (`data.host`, released by its `release` = drop glue via `type_release`), so a registry entry keeps the providers alive after the caller's host handle is dropped, and they close when the registry (or the last other holder) drops (`adastra_exterra_host_test`). `Arc<dyn DynResourceType>` is `node.resource_shared` = `shared.type(resource_owned)` where `resource_owned` is a destructor over the `AdastraDynResourceType` interface whose destroy calls its `release()` method (the JVM form of the trait object's drop glue; every implementation declares it). The registry is owned storage (`registry_owned`/`registry_ref`/`registry_mut`, entries are counted holders dropped by the registry's destructor, `registry_copy` clones them); the engine clones a holder per job (`engine.held` keeps it until the run ends, `run_op` holds its own clone during the operation) and `fetch_live` holds one for the call. |
| `schema.rs` | `adastra_exterra_schema` | sources, maskoids (the `ExterraMaskoid` tagged union, Rust `Maskoid`: `any/bool/float/int/null/string`, `const_string`, `list/option/set/string_map`, `record`, `tagged_union`, `tuple`, `ref`; decoded once by `maskoid_from_value`), trim, hashing, `schema()`; plus the exterra crate's schemask/cty code. |
| `codegen.rs` | `adastra_exterra_describe` (names, trim, model) + `adastra_exterra_generate` | naming identical (`camel`/`snake`/`ident` with the Rust keyword list, `Build<N>`, `<N>Input`, `<N>Ref`, setters, `_after`…`_add`, refs `_of`/`_base`/`_field`/`_<ident>`); list/map refs are per-level `<Camel>Ref {base}` records (`ListIntRef`, `MapListIntRef`, `ListFakeDbInstanceOutputsUsersRef`, …) with `<snake>_ref_get(ref, at|key)` getters that return the element's ref record (`<N>Ref` for records, `<ElemCamel>Ref` for nested collections) or `<ElemCamel>Field` for leaves, so `x.lists[0][1]` is `list_int_ref_get(list_list_int_ref_get(<refs>_lists(x), 0), 1)`; record members `<ref>_<ident>` return the collection ref record and `<ref>_<ident>_get(ref, at)` stays as a one-level shortcut (instead of `ListRef<T>`/`MapRef<T>` generic types). Each non-input record also gets a `<N>` value record (`FakeDbInstanceOutputs`) of all member shapes. The generated model is read strictly (`model_string`/`model_bool`/`model_items`: a missing or mistyped key is a captured error, never a default); setters and node build-record field names come from the model (`setter`, `node_ident`). |
| `generate.rs`, `lib.rs::generate` | `gen.trim`, `gen.describe`, `gen.generate`, `gen.generate_fixtures`, `gen.describe_fixtures` | provider id must be an identifier (checked in the describe helper). A `SchemaError` of the describe helper (include/exclude of missing or required fields, mixed providers, unsupported shapes, no types) is a captured compile error `exterra: <id>: <text>` at the `gen.describe`/`gen.generate_fixtures` call (the helper exits 1 with the text on stderr), not a panic. |
| `fetch.rs` | `adastra_exterra_describe` (archive extraction, describe), `adastra_exterra_resources` (`platform`, `platform_check`) | download: changes 1 and 2; a bad archive (not a zip, missing binary entry) is a captured compile error at the `gen.describe` call. |
| `download.rs`, `bin/download.rs` | — | changes 1 and 2. |
| `migrate.rs` | `adastra_exterra` (adopt: takes the state by value and returns the owned `adopt_outcome_owned` `{error, report, state}` with `adopt_outcome_into_parts`/`adopt_outcome_store`, the engine outcome shape; read_state, traversal, Address), `adastra_exterra_migrate` (found, providers, lock_versions, render, emit, generate, cli), `adastra_atz` (AST builders), `adastra_migrated` (runtime helpers of generated graphs) | emits `graph.atz` + `providers.atz` (change 1, 2). The two files are written as plain JSON: the ecosystem has no zstd compressor for the JVM (`code/compress` is inflate/zip only) and the compiler's module loader accepts an uncompressed module (it checks the zstd magic first). Maskoids are matched as the union (no Rust-type-text discriminators); a reference through nested collections chains the generated per-level getters (`x.lists[0][1]` ⇒ `list_int_ref_get(list_list_int_ref_get(<refs>_lists(x), 0), 1)`); `migrated.todo(...)` (Rust `todo!(...)`) is emitted where Rust emits `todo!`: a missing required field, a value of the wrong shape, an unsupported attribute. `adopt` borrows the state (`state_mut`) and returns `{error, report}` (Rust takes `State` by value and returns `Outcome<Vec<NodeId>>`). |
| `bin/migrate.rs` | `adastra_exterra_migrate.main` (`TERRAFORM_DIR OUT_DIR ADASTRA_DIR`) | |
| `testgen/` | `code/adastra/migrated_test/graph.atz` golden (compiled by `adastra_exterra_migrated_test` against the hand-written fixture module `migrated_test/providers.atz`) + `migrated_test/providers.generated.atz` (the exact `providers.atz` the migration emits, with its `FILL-IN` URL/hash placeholders; compared only, never compiled) | |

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

- Debug-formatted texts (`{:?}`) are hand-written: `outcome_debug_text`/`created_debug_text` ("returned an outcome of
  another kind"), `plan_text` ("act on N with plan …", the variant names without payload fields other than `dirty`),
  `node.debug_quote` (string Debug; escapes `"`, `\`, `\n`, `\r`, `\t` and control characters as `\u{..}`, but not the
  other characters Rust's `char::escape_debug` escapes), and the "cannot set … that are not a map" panic prints the
  target with `value.text` instead of the `Expr` Debug form.
- Other known text differences: JSON syntax errors in a stored state ("malformed json", "unexpected end of json",
  "trailing characters after the json value", …) are the port parser's texts without serde_json's "at line L column C";
  the `value.put` panic is "cannot index <value text> by key <key>" (Rust: "cannot index <Debug> by key").
- `value.put` cannot autovivify a null into an object (Rust's `IndexMut` turns `Null` into `{}`): a value variant is
  not replaced in place, so `put` on null panics like Rust does for other non-objects.
- `took` durations round half-up at tenths of the elapsed nanoseconds where Rust's `{:.1}` rounds the exact binary
  `f64` of `as_secs_f64()`.
- `is_terminal` is Linux-only (`/proc/self/fd`).
- `inline.implementation` (Rust `Option<Arc<dyn DynResourceType>>` inside `NodeDef`) holds one counted holder that is never
  released: node defs and graphs are plain records in host collections (cloned freely), not owned storage. The engine takes its own
  clone per use. The inline implementations (`InlineType`, the env type) own nothing with drop glue, so nothing observable changes.
- Reflection that remains (grep of `code/adastra/*.atz`, 2026-12-25, after the reflection removal): one step.
  `adastra_bundle` loads a stored bundle's entry with `java.util.ServiceLoader.load(Function.class, loader)` over the
  bundle jar's `URLClassLoader`: the JDK reads `META-INF/services/java.util.function.Function` and instantiates the
  named provider class (`<prefix>/Entry<uid>`, assembled by `adastra_bundle_kit.resource_jar`: a no-argument
  constructor and `apply(Object)` that unpacks a `String[]` and calls the bundled static entry). That name-based load
  is the only reflective step, and it is unavoidable: the bundle is code stored in the state by an earlier program,
  so its classes are only known by name at run time and must come from their own class loader (parent = bootstrap,
  so the bundle's relocated copies of the adastra classes never clash with the running program's). After that one
  instantiation every call is a typed `Function.apply` (guarded by `executor.catch_unwind_of`, so a panic in bundled
  code is still the op failure "bundle code failed: …"). The sorted-map `Comparator`s, the operations test's
  `Runnable` and the test kit's `LongBinaryOperator` are `java.implementation_declare` host-interface
  implementations; `adastra_exterra_resources` gets its resource anchor class from `java.class_of` (an `ldc` of the
  class constant, which also pulls the resource jar into the app). Values that carry bound data are
  object-interface implementations holding it in their inner record (no `MethodHandle.bindTo`, which is gone with
  `engine.to_handle`): `node.ref_map_type` (`expr_map_over`; `AdastraRefIdentity`, `AdastraRefWeaken`, the engine's
  `AdastraPlaceRefMap` over the expansion place), `node.type_known_type`/`node.node_outer_type`
  (`validate_within`; `AdastraRegistryKnows` over the registry, `AdastraWorkKnows` over the work map,
  `node.never_outer()`), the engine's `AdastraAlignEq` (`AdastraJsonEq`, `AdastraPartialEq` over the compared
  lists) and `typed.inline_fn_type` (`AdastraInlineFn`, Rust's inline closure; `typed.inline_fn_plain` wraps a plain
  function, which `inline.node` needs for its bundle, and the revisions test's expiring counter is `RevTickFn`).
