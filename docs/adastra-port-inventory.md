# adastra port inventory (2026-12-26, updated 2026-12-29)

Port of the Rust crates `adastra` 0.3.2 (b70e58b; updated from 0.1.8 / 2caafe9 on 2026-12-26 to 0.3.1 ef158fe, then the 0.3.2 drift fix 886058a on 2026-12-27; library + `app` feature), `adastra-macros`, `exterra-adastra`
(exterra/src incl. `migrate`), `exterra-adastra-testgen` and the four `examples/` into one ecosystem project
`code/adastra` on the jvm target. Rust sources: `.work/adastra-src/source`.

Generic modules the port needed live in their own projects (moved out of `code/adastra` on 2026-12-29): `code/json/json_java.atz` (json on the java target) and `code/json/json_dynamic_value.atz` (a JSON value for const code, formerly `jv`), `code/jvm/java_console.atz` (`System.out`, `app_of`/`app_of_main`) and `code/jvm/java_system.atz` (`System.getProperty`), `code/protobuf/proto.atz` + `proto_load.atz` (+ `proto_test_kit`), `code/tfplugin/tfplugin.atz` (the pinned tfplugin5/6 descriptors). Their tests are under `tests/json`, `tests/protobuf`, `tests/tfplugin`.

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
   One archive is one provider object: `gen.provider({id, archive})` wraps the verified zip as-is (stored, not
   inflated) in a resource jar (`exterra/providers/<id>/provider.zip` plus a marker class
   `exterra/providers/<id>/Provider`) once, and every `gen.describe({provider, config})` of it shares that object,
   so a providers module with several trims of one archive stores the archive and jar once. The program unpacks the
   binary when it starts the provider (`resources.extract`: the single `terraform-provider-<id>*` entry, streamed to
   a temporary file), the same function the describe helper uses on the archive file.
2. **No signature verification** ("verifying signatures is an external concern"). The signers file
   (`adastra-signers.json`, PGP key check of `*_SHA256SUMS.sig`) is not ported.
3. **Target: JVM only** ("1. JVM").
4. **State stores: local files only** ("2. Local only to start", answering the question about the GCS/S3 state
   stores). `gcs.rs`, `s3.rs`, `tests/gcs.rs`, `tests/s3.rs` are not ported.
5. **Dynamic codegen at compile time.** `codegen.rs` text emission → `adastra_exterra_describe` (Java helper
   jar run by `exec` at compile time: model JSON incl. docs) + `adastra_exterra_generate` (records and
   functions created in the compiler). Doc comments survive only as the `model`/`docs` data because
   generated functions have no doc slot.
6. **No registration for custom code.** `adastra_custom` bundles the resource implementation into
   a relocatable JVM class set stored with the state (`state.types`), loaded by `adastra_bundle`. (Upstream 0.3.1
   removed inline nodes; the port's `adastra_inline` went with them. Bundles stored by 0.1.8-era programs, whose
   typed records still carry the removed `expiring` flag, are not migrated.) The bundle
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
| prost | `adastra_exterra_pb` | protobuf wire format (prost semantics: last-wins scalars, merged repeated embedded messages, group skipping, tag validation, strict UTF-8 strings). Field numbers come from the tfplugin5/6 `.proto` descriptors through `proto.field_number` at compile time (`code/tfplugin/tfplugin.atz` over `code/protobuf`), one helper (`adastra_exterra_fields`) instead of a constant block per field, one constant per protocol (`n5_*`/`n6_*`), including the synthetic map-entry messages (`…ResourceSchemasEntry.key`/`value`). |
| rmpv | `adastra_exterra_msgpack` | `Value` ↔ msgpack with the Rust forms (sint/uint compact ints, f64, str8/16/32, fixext1 `0` = unknown, ext → unknown, bin → base64). |
| `provider/v5.rs`, `v6.rs`, `v_.rs` | `adastra_exterra_client` (`get_schema`, `configure`, `plan`, `apply`, `read`, `import_`, `read_datasource`, `upgrade`, schema conversion) + `adastra_exterra_session` (`provider_*`, `ensure_configured`, diagnostics) | one multiplexed HTTP/2 connection per provider with a daemon reader thread and per-call mailboxes; the connection is opened lazily and reopened on the next call after it dies (Rust: one tonic channel); `OnceCell` configure = lock + atomic flag; ephemeral resources: `open`/`renew`/`close` RPCs (`client.rpc_open/renew/close`, `session.provider_open/renew/close`, Rust `Opened {result, private, renew_at}`/`Renewed`; `renew_at` is an `ExterraSystemTime {seconds, nanos}` (Unix epoch) converted from the protobuf Timestamp with prost's normalize and `SystemTime` range error text); Rust's `Drop` (kill + wait) is `session.provider_drop` (client close, `destroyForcibly`, `waitFor`; named `drop` because `provider_close` is the ephemeral Close RPC), which the owned host runs for every provider it started when its last holder drops (see `runtime.rs` below); a closed client fails every later call with "provider closed". |
| `encoding.rs` | `adastra_exterra_encoding` | |
| `lib.rs` | `adastra_exterra_schema`, `adastra_exterra_session` | block → schemask, Provider ops, ApplyFailed/RequiresReplace texts, `EPHEMERAL` type prefix (`schema.ephemeral_prefix`, `ephemeral.`), `list_ephemeral_types`, ephemeral schemas in `get_schema`. |
| `bin/main.rs` (CLI) | — | the compile-time path is the describe helper jar (`provider ARCHIVE NAME TRIM [TYPES_JSON]`) calling the same library. |

Unit tests: `adastra_exterra_hpack_test`, `adastra_exterra_h2_test` (scripted `io_type` fakes), `adastra_exterra_pb_test`,
`adastra_exterra_msgpack_test`, `adastra_exterra_encoding_test` (incl. `state_blocks_are_optional_only_when_terraform_can_leave_them_out`), `adastra_exterra_host_test` (provider processes are
gone after the host is dropped, Rust `test_provider_process_exits_on_drop`). End to end: `adastra_exterra_provider_test`
against null 3.2.4 / local 2.5.3, which also asserts go-plugin's info-level "configuring server automatic mTLS" line
as the Rust test does. `test_ephemeral_resources_open_and_close` is `adastra_exterra_ephemeral_test` against local 2.8.0 (`providers.local_ephemeral`; a separate program because its provider id `local` collides with local 2.5.3's resource jar; x5 only, the release ships only the x5 binary).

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

Collections are the java target's typed host collections (`java.list{element}`, `java.map{key, value}` = `TreeMap`
as a typed `SortedMap` with `get` returning an option, `java.set{element}` = `TreeSet`, iterators; Rust's `BTreeMap`/
`BTreeSet`/`Vec`), e.g. `value.value_list`/`value_map` for array/object payloads, `value.string_list` for NodeIds, the
engine's maps and stacks, the typed layer's `t_list`/`t_map` (tuples stay raw `Object[]`). Remaining documented
deviations from Rust in the type model: host collections inside owned records are not borrow-tracked; `readonly.sealed` is not used (sealing is per binding, the port's frozen values
cross function boundaries as readonly views or owned values). The engine outcome has Rust's shape
(`Outcome { error, report, state }`, split with the owned `into_parts()`); `*into = state` (`Outcome::store`) is
`state.state_assign`, whose body is `into := state.move()` through the `mut` borrow (Rust's whole-value replace: the
old owned fields are dropped, the new value is moved in).

## Rust → port map

### adastra crate (`src/`)

| Rust | Port | Notes |
|---|---|---|
| `value.rs` | `adastra_value` | Value/Expr/Field/Path/Pattern/Reference/Target/Seg/PatSeg, markers, serde ↔ `*_to_value`/`*_from_value`/`parse`/`text`. serde_json's float text (zmij: fixed notation for decimal exponents -5..=15, otherwise `d.ddde±N`) reproduced in `shortest_float`; markers `$unknown`/`$redacted`/`$ephemeral` (an `ephemeral` hash, or `null` = `gone`), `to_json` (Rust `Value::to_json`) and `json_text` (serde_json text of a `Json`, used where Rust prints a `Json`); schema JSON verified byte-identical against the Rust crate. `IndexMut` is Rust-faithful through a holder record (the JVM value model cannot replace a caller's place through a `mut` reference, docs/borrows-per-target-2026-11-20.md): `cell_type` (`AdastraValueCell`, one `value` field), `cell_new(v)`, `cell_put(cell, key, x)` (a `Null` field becomes `{}`, then the entry is set) and `cell_put_path(cell, keys, x)` (`v[k1]…[kn] = x`: missing or `Null` intermediate entries become objects in their parent map); indexing a non-object panics with Rust's "cannot index <Debug> by key" (`debug_text` = the derived `Debug` of `Value`, checked against the Rust crate in `adastra_value_test`/`adastra_value_panic_test`). `put(v, key, x)` is `Map::insert` on a value the caller already holds as an object (same panic on anything else, including null). The cell is used exactly where Rust indexes mutably into a place the code itself has not made an object: the mock resource's update/import/refresh outputs (`adastra_test_kit`, `tests/common/mod.rs`), the examples' create/update outputs (`ex.put_text`/`ex.merge_into`), the nested chains of `tests/patterns.rs` (env def downgrade) and `exterra/src/tests/schema.rs` (`set_path`). Rust's non-test code has no `IndexMut` on `Value`/`Json`. Payloads are typed: `value_list` (`java.list{value_type}`), `value_map` (`java.map{string, value_type}`). Text ordering (`compare_text`, map keys) is code-point order (= Rust's UTF-8 byte order; `compare_text` ranks surrogate code units above the BMP). |
| `refs.rs` | `adastra_typed_ref` (`refs_of`, `ref_index`, `ref_key`, `ref_field`, `ref_weak`; re-exported as `typed.*`) | `Referable` is type-level dispatch: each generated record has `<record>_ref_of`/`_ref_<key>`/`_ref_field`/`_ref_base` (e.g. `bucket_outputs_ref_of`); collection members are reached with `_ref_<key>_get(ref, index|key)` (generated providers: per-level `<Camel>Ref` getters, see `codegen.rs`). |
| `node.rs` | `adastra_node` | NodeDef/NodeId/TypeId/Edge/EventRef/ChangePolicy/FieldOverride; `def_new` (expr) + `def_new_field` (copies a Field's overrides). `expire_after: Option<Duration>` is a host `java.time.Duration` (`node.duration_type`, `duration_from_secs`, builder `def_expire_after`), stored in the state exactly as serde writes `std::time::Duration` (`{"secs":N,"nanos":N}`). Op `release` (text "release", observe context "releasing") replaces `fetch`; `Created` is `{hold, outputs, provider_state}`; input attrs `{ephemeral, policy, sensitive, unordered}`, output attrs `{ephemeral, sensitive}` (`schema_ephemeral_input`, `schema_unordered_input`, `schema_input_ephemeral`, `schema_input_unordered`, `schema_has_ephemeral_outputs`, `schema_target_ephemeral`, `schema_strip_ephemeral`). NodeId is `value.string_list` (`java.list{java.string}`) of segments (`nid_type`; equality `nid_same`, order `nid_compare`, text joined with `/`, sorted maps via `nid_map_new`). |
| `graph.rs` | `adastra_node` (`graph_*`, `validate_within`) | builders are mutating functions. |
| `apply/engine.rs`, `ready.rs`, `resolve.rs`, `mod.rs`, `diff.rs` | `adastra_engine`, `adastra_report` | Futures → coroutines (`java.coroutine_declare`, virtual-thread frames) spawned on an `executor_java` set and resumed in launch order like `FuturesUnordered` on one task; Rust's IO awaits are `executor.run_io_of({type})` calls on `ctx.io` (the call runs on its own virtual thread while the job yields); a panicking operation becomes a failed "operation panicked" through `executor.catch_unwind_of` (Rust `catch_unwind` in `run_job`); `parallelism` bounds in-flight jobs. `Outcome { error, report, state }` → owned `outcome_owned`/`refresh_outcome_owned` returned by `apply_with`/`refresh_with` (state taken by value); `Outcome::into_parts` → `outcome_into_parts`/`refresh_outcome_into_parts`, `Outcome::store` → `outcome_store`/`refresh_outcome_store`. Ephemeral values (0.3.1): held values from `Created.hold` are released through the resource's `release` op when a run ends (`release_held`), readers of a lost ephemeral output demand its regeneration (`needs`/`recomputes`, `AdastraGone`), `Options.now` (`options_now`, host `java.time.Instant`) drives `created_at` and `expire_after` replacement. Refresh drift compares only the inputs (ephemeral fields blanked); changed outputs are stored without counting as drift (0.3.2). |
| `error.rs` | `adastra_node` (`apply_error_type` kinds), `adastra_resource` (`op_error_type`) | Display texts as Rust (`node.apply_error_text`, `resource.op_error_text`); the remaining text differences are listed under Known residual differences. |
| `state.rs` | `adastra_state` | STATE_VERSION 6 (4..=6 accepted; older states migrate like Rust: `$expired` markers renamed to `$ephemeral`, `expire_after: null` on defs, `created_at` = now on instances), `Instance.created_at`, `types` map (change 6). Decoding is typed like serde: every field is read with its type (`node.need`/`need_string`/`need_long`/…, `nid_parse`), a missing or mistyped field is `Corrupt` with serde's wording (``missing field `x` ``, `invalid type: …, expected …`), `None` fields are options. `std::mem::take` → `state_take`, `*into = state` → `state_assign` (field-wise, see above), `State::clone` → `state_copy` (structural). |
| `store.rs` | `adastra_store` | `StateStore` → `store.store_type` (`java.object` `AdastraStateStore`: `load`/`lock`/`save`/`unlock`, all throwing `store_error_type`); `FileStore` → `file_store_new(path)` (an implementation of it): lock, revision, conflict texts. |
| `fixup.rs` | `adastra_fixup` | `import_`/`import_with` take the state by value (`state_owned`) and return the owned `import_outcome_owned` `{error, report, state}` (Rust `Outcome<Option<InstanceId>>`), split with `import_outcome_into_parts` (`{state, result}`, `result`: `import_result_type` = Rust `Result<Option<InstanceId>, Error>`) or stored with `import_outcome_store`. |
| `sanitize.rs` | `adastra_sanitize` | |
| `render.rs` | `adastra_render` | ansi/markdown/plain. |
| `observe.rs` | `adastra_observe` | events, Log/Collect, stderr format; `is_terminal` via `/proc/self/fd` (Linux). |
| `typed.rs` | `adastra_typed` (compile-time generator), runtime in `adastra_typed_shape` (shapes, flags, `shape_check`/`shape_normalize`, decode/encode, shape values), `adastra_typed_runtime` (created/instance/observed records, `resource_iface`, `typed_type`, `typed_resource`), `adastra_typed_convert` (Value converters, member helpers, ephemeral representations); model `adastra_typed_model`; the generated records' def holder is `adastra_gen_kit.def_holder_*` (shared with exterra); every runtime name stays exported as `typed.*` | Typed resources are typed at compile time: `typed.resource({name, type_id, stateless?, inputs, outputs, state?, delete_params?, records?})` and `typed.records({…})` are const functions that generate the records, `Build<N>`, setters, `<Shape>Field` records, ref accessors, shapes and the `<N>Resource` interface + bridge (implement it with `java.implementation_declare`/`implementation_method`, register with `<n>_typed`). Generated names derive from `name` alone (snake form by `adastra_typed_model.snake`; JVM declarations are uniquified by the java target, so there are no prefixes). Field types are typed descriptor objects (`adastra_typed_model`: an object wrapping one union, built by `typed.t_*`, never text): `typed.t_string/t_bool/t_float/t_null/t_any`, integer widths `t_i8`…`t_u64`, `t_option/t_list/t_set/t_map/t_tuple/t_record`, `t_set_unordered` (Rust `Set<T>`: insertion order, `unordered` input attr, equality = Rust's `PartialEq` (sorted serialized element texts) as the generated `<set>_eq`, e.g. `set_unordered_string_eq`, over `typed.set_unordered_same`; `t_set` stays `BTreeSet`), `t_ephemeral` (Rust `Ephemeral<T>`: ephemeral schema attr, `<Name>Created` records with it stripped, JVM members `AdastraEphemeral<Scalar>` / generated `Ephemeral<Name>` tagged `{first, nonfirst}`; nesting one in another is the compile error "`Ephemeral<T>` cannot contain another `Ephemeral`; everything within it is already ephemeral"); the `expiring` and `ephemeral` flags do not exist (`typed.flag` has no such member); `stateless: true` gives an interface with only `create` (delete ok, import fails, refresh echoes, update = create; declaring state or delete params is a compile error); flags (`flags: (typed.flag.replace, ...)`, flag objects `inert/replace/update/sensitive`) and `skip_none` per field; records may recurse through option/list/set/map (direct self-containment, also through tuples, and flags under a recursion are compile errors). At runtime the shapes do serde's work: `shape_check` (validation, serde's texts) + `shape_normalize` (canonical form, as a serde round trip). `unless_dry` is in `adastra_resource` and behaves as Rust's (`unknown` when dry, else the literal; the result is the untyped `node.field_type`). |
| `expand.rs` | `adastra_typed_runtime` (`typed_expander`, `register_expander`; re-exported as `typed.*`) | |
| `env.rs` | `adastra_typed_env` (runtime: `env_register_with`, `field_env_with`), `adastra_typed` (`typed.field_env({graph, name, type})`, `typed.env_register({registry, type})`, const functions over a `typed.t_*` type) | registered types `adastra:env` (string) and `adastra:env:<id>` per type, as Rust. A type Rust has no `EnvValue` for (Rust: a trait-bound compile error) is a compile error at the call: "an environment variable holds a string, bool, integer, float, JSON, map, option or vec value" (`adastra_typed_fail_env_shape`). |
| `inline.rs` | — | removed upstream in 0.3.1 (with `adastra_inline`, its test and fail test). |
| `resource.rs` | `adastra_resource`, `adastra_node` (Schema) | trait objects → `java.object` interfaces (`resource.resource_type` = `AdastraDynResourceType`, `resource.expander_type`); Rust default methods → shared functions (`default_plan`, `default_refresh`, `default_import`); the `release(ctx, hold)` op defaults to doing nothing. The registry rejects nested ephemeral patterns with Rust's text. Every implementation also declares `destroy()`, the JVM form of the trait object's drop glue (called by `resource_owned`'s destructor). |
| `app.rs` | `adastra_app` (CLI syntax `adastra_app_cli`) | `Command`/`Output`/`RenderDiffArgs`/`Format` are a themodel model (`adastra_app_cli`: a root struct `adastra {command}` around the `command` union, since `derive` needs a struct root) derived by aargvark (`ag.derive`), `break_help` on the root (`#[vark(break_help)]`), subcommand token `render-diff` for the `render_diff` variant; the java types and constructors (`command_type`, `format_*`, `output_type`, ...) come from its `themodel_java` graph, and `command_vark` is aargvark_java's `main` (the crate's `vark::<Command>()`). Help (`-h`/`--help`) on stdout, exit 0; a parse error reported on stderr, exit 1, both aargvark's texts; `AARGVARK_COMPLETE` completes. Failed run: the error on stderr, exit 1; success: exit 0. Ctrl-C (Rust: `tokio::signal::ctrl_c` sets `cancel`): one shutdown hook per locked run plus a `CountDownLatch`; the hook prints "interrupted; finishing the operations in progress, then saving the state", sets `cancel` and waits for the latch, which is counted down only after the final save and the unlock. The exit code is decided by the run: `main` and the hook race for one `AtomicBoolean` claim. When `main` wins (no signal before the code was decided) it exits as usual (`System.exit(code)` for a failure, return for success). When the hook wins it waits for the run's latch and then for a second latch that `main` counts down after storing the decided code (also on a panic, code 1), and calls `Runtime.halt(code)` itself, so the JVM never finishes the shutdown with the signal status (130); `main` only hands the code over. A Ctrl-C after the run finished therefore also exits with the run's code (Rust's tokio handler keeps SIGINT from killing the process). Library `app.run` callers have no exit to decide: their hook only cancels and waits for the save. `main`/`main_code` borrow the registry (`resource.registry_ref`, Rust `main(.., &registry)`) and pass the borrow straight through `executor.block_on_of` to the suspending run. Tested by `adastra_app_test`, which sends SIGINT to a child process running the app. |
| `redact-env` feature | `adastra_config.redact_env` const (default false) with the three branches in `adastra_typed_env` | compile-time feature → const module. |

### adastra-macros (`macros/`)

`#[record]`, `resource!` generate Rust structs/impls. The port's equivalents are const functions that
generate typed records and functions at compile time: `resource!` → `typed.resource({...})` (see `typed.rs`; generated
inputs/outputs/state/delete-params records with int widths, sets, options, `skip_none` and recursion, typed setters and
refs, the `<N>Resource` interface); a bundled custom resource (change 6) registers the implementation with
`custom.register({registry, typed: {...}})` (`adastra_custom`); `#[record]` → `typed.records({
records})` (each record `{name, fields}`); `#[stateless]` → `stateless: true`.

### exterra-adastra (`exterra/src/`)

| Rust | Port | Notes |
|---|---|---|
| `runtime.rs` | `adastra_exterra` (+ `adastra_exterra_session` for the exterra-crate Provider) | Host, ExterraType, ops, logged decorator, register_all/register_generated, adopt helpers. Refresh keeps the prior stored form where only null vs empty list/map differs (`exterra_keep_prior_empties`, Rust `keep_prior_empties`, 0.3.2). The exterra crate itself is ported in the modules listed in the protocol-stack section above. The host keeps a lock around its provider pool only (Rust: `Mutex<HashMap>`). `Arc<Host>` is `shared_java` over the owned host: `host_new`/`host_new_with_log` return `host_arc` (`shared.type(host_owned)`, `host_ref` its borrow); `host_owned` is a destructor over `{closer, pool}` that closes every provider process (client close + destroyForcibly + waitFor) when it drops, i.e. when the LAST holder drops (Rust `Provider::drop` kill+wait). Each exterra resource type (`ExterraType.host: Arc<Host>`) holds its own counted clone of the host (`data.host`, released by its `destroy` = drop glue via `type_destroy`), so a registry entry keeps the providers alive after the caller's host handle is dropped, and they close when the registry (or the last other holder) drops (`adastra_exterra_host_test`). `Arc<dyn DynResourceType>` is `node.resource_shared` = `shared.type(resource_owned)` where `resource_owned` is a destructor over the `AdastraDynResourceType` interface whose destroy calls its `destroy()` method (the JVM form of the trait object's drop glue; every implementation declares it). The registry is owned storage (`registry_owned`/`registry_ref`/`registry_mut`, entries are counted holders dropped by the registry's destructor, `registry_copy` clones them); the engine clones a holder per job (`engine.held` keeps it until the run ends, `run_op` holds its own clone during the operation). |
| `schema.rs` | `adastra_exterra_schema` | sources, maskoids (the `ExterraMaskoid` tagged union, Rust `Maskoid`: `any/bool/float/int/null/string`, `const_string`, `list/option/set/string_map`, `record`, `tagged_union`, `tuple`, `ref`; decoded once by `maskoid_from_value`), trim, hashing, `schema()`; plus the exterra crate's schemask/cty code. |
| `codegen.rs` | `adastra_exterra_describe` (names, trim, model) + `adastra_exterra_generate` | naming identical (`camel`/`snake`/`ident` with the Rust keyword list, `Build<N>`, `<N>Input`, `<N>Ref`, setters, `_after`…`_add`, refs `_of`/`_base`/`_field`/`_<ident>`); list/map refs are per-level `<Camel>Ref {base}` records (`ListIntRef`, `MapListIntRef`, `ListFakeDbInstanceOutputsUsersRef`, …) with `<snake>_ref_get(ref, at|key)` getters that return the element's ref record (`<N>Ref` for records, `<ElemCamel>Ref` for nested collections) or `<ElemCamel>Field` for leaves, so `x.lists[0][1]` is `list_int_ref_get(list_list_int_ref_get(<refs>_lists(x), 0), 1)`; record members `<ref>_<ident>` return the collection ref record and `<ref>_<ident>_get(ref, at)` stays as a one-level shortcut (instead of `ListRef<T>`/`MapRef<T>` generic types). Each non-input record also gets a `<N>` value record (`FakeDbInstanceOutputs`) of all member shapes. The generated model is read strictly (`model_string`/`model_bool`/`model_items`: a missing or mistyped key is a captured error, never a default); setters and node build-record field names come from the model (`setter`, `node_ident`). As 0.3.1: the described types are `for_adastra` (max-1 blocks are records, optional unless required in Terraform) and the outputs are the applied state (`desc_applied_state`: a state option is unwrapped unless the param is an optional non-computed one); member refs follow Rust's `ref_ty` (records → `<N>Ref`, lists/maps → collection refs, everything else incl. options and sets → `<Shape>Field`, no `required` accessor); `::adastra::Set<T>` is the `set_unordered` kind (`SetUnordered<X>Field`, `set_unordered_<x>_add/_field`); write-only inputs and ephemeral outputs are `Ephemeral<X>Field` (`ephemeral_<x>_of` = `Field::to_ephemeral`, `ephemeral_<x>_to_non_ephemeral`); `sensitive` is the field's own flag; nodes get `<snake>_expire_after(n, java.time.Duration)`. |
| `generate.rs`, `lib.rs::generate` | `gen.provider`, `gen.trim`, `gen.describe`, `gen.generate`, `gen.generate_fixtures`, `gen.describe_fixtures` | provider id must be an identifier (checked in the describe helper). A `SchemaError` of the describe helper (include/exclude of missing or required fields, mixed providers, unsupported shapes, no types) is a captured compile error `exterra: <id>: <text>` at the `gen.describe`/`gen.generate_fixtures` call (the helper exits 1 with the text on stderr), not a panic. |
| `fetch.rs` | `adastra_exterra_resources` (`extract`, `platform`, `platform_check`), `adastra_exterra_describe` (describe) | download: changes 1 and 2; a bad archive (not a zip, missing or ambiguous binary entry) is a captured compile error at the `gen.describe` call (the describe helper extracts it with `resources.extract`). |
| `download.rs`, `bin/download.rs` | — | changes 1 and 2. |
| `migrate.rs` | `adastra_exterra` (adopt: takes the state by value and returns the owned `adopt_outcome_owned` `{error, report, state}` with `adopt_outcome_into_parts`/`adopt_outcome_store`, the engine outcome shape; read_state, traversal, Address), `adastra_exterra_migrate` (found, providers, lock_versions, render, emit, generate, cli), `adastra_atz` (AST builders), `adastra_migrated` (runtime helpers of generated graphs) | emits `graph.atz` + `providers.atz` (change 1, 2). Rust's two header comment lines ("Generated by exterra-adastra-migrate from Terraform …", "Resolve every todo!() …") are not emitted: a module is a list of expressions and the syntax has no comment node. Texts as Rust: `${}` interpolations unwrap to `""`, version pins strip leading `=` then trim with Rust's `char::is_whitespace` (`trim_rust`), every Rust `trim()` is `trim_rust`. The two files are written as plain JSON: the ecosystem has no zstd compressor for the JVM (`code/compress` is inflate/zip only) and the compiler's module loader accepts an uncompressed module (it checks the zstd magic first). Maskoids are matched as the union (no Rust-type-text discriminators); a reference through nested collections chains the generated per-level getters (`x.lists[0][1]` ⇒ `list_int_ref_get(list_list_int_ref_get(<refs>_lists(x), 0), 1)`); `migrated.todo(...)` (Rust `todo!(...)`) is emitted where Rust emits `todo!`: a missing required field, a value of the wrong shape, an unsupported attribute. `Address.mode` is `exterra.tf_mode_type` (`data`/`ephemeral`/`managed`, Rust `Mode`, `tf_mode_prefix`); references walk the applied state like Rust (an aggregate, an optional attribute read as present, or an ephemeral resource becomes `typed.ref_field` over `<refs>_base` + `typed.ref_key`/`ref_index`, with Rust's notes); write-only params are wrapped with `ephemeral_<x>_of`; environment variables are `typed.field_env({graph, name, type})` and the graph module exports `register_env(registry)` (`_registry` when it reads none) with one `typed.env_register` per distinct type. |
| `bin/migrate.rs` | `adastra_exterra_migrate.main` (`TERRAFORM_DIR OUT_DIR ADASTRA_DIR`) | |
| `testgen/` | `code/adastra/migrated_test/graph.atz` golden (compiled by `adastra_exterra_migrated_test` against the hand-written fixture module `migrated_test/providers.atz`) + `migrated_test/providers.generated.atz` (the exact `providers.atz` the migration emits, with its `FILL-IN` URL/hash placeholders; compared only, never compiled) | |

### examples (`examples/`)

| Rust | Port |
|---|---|
| `cloud-run-hello` | `adastra_example_cloud_run_hello` (+ `_test` = its `#[cfg(test)]`) |
| `flatcar-https` | `adastra_example_flatcar_https` (+ `_test`; the stateless CertificateMapUri via `custom.register`) |
| `nat-gateways` | `adastra_example_nat_gateways` (+ `_test`) |
| `nixos-image` | `adastra_example_nixos_image` (+ `_test`; NixImage and the stateless PublicUrl via `custom.register`) |
| `adastra-lock.json`, `adastra-signers.json` (google 8.12.0) | `adastra_example_providers` (releases.hashicorp.com URL + the lock's linux_amd64 sha256; changes 1 and 2) |

Shared helpers: `adastra_example_kit` (field literals, mock registration `mock_registry(registry, graph, mock)` into a caller's registry like the Rust tests' loops, `exec`, CLI entry); `java_console.app_of_main` (`code/jvm/java_console.atz`) builds a program from its `main` function (replaces the per-module `module.run` boilerplate everywhere). The examples are written as pipe chains (`(f a) | g b` instead of nested calls). The examples build their programs (`app`) against the real google
provider schema at compile time; running them needs GCP credentials and is not part of the tests.

## Tests

| Rust | Port |
|---|---|
| `tests/app.rs` | `adastra_app_test` |
| `tests/operations.rs` | `adastra_operations_test` (+ `adastra_node_panic_test` for the `should_panic` test) |
| `tests/patterns.rs` | `adastra_patterns_test` (the `redact-env` branch of the env test is not run: non-default build). The tests that set environment variables (env, env reread, older states migrate) run their phases in a child JVM with the variables set (`ProcessBuilder`), since a JVM cannot change its own environment. |
| `tests/render.rs` | `adastra_render_test` |
| `tests/revisions.rs` | `adastra_revisions_test` (same 3 s scheduling budget) |
| `tests/typed.rs` | `adastra_typed_test` |
| `tests/common/mod.rs` | `adastra_test_kit` |
| `tests/gcs.rs`, `tests/s3.rs` | — (change 4) |
| `exterra/src/tests/schema.rs` | `adastra_exterra_schema_test` + `adastra_exterra_schema_fail_*` (build failures; error texts are not asserted by rule) |
| `exterra/src/tests/runtime_errors.rs` | `adastra_exterra_errors_test` |
| `exterra/src/tests/null_provider.rs` | `adastra_exterra_provider_test` (null 3.2.4 / local 2.5.3 as the Rust lock; also Rust's datasource/create-failure/plan/refresh cases). Log-handler test asserts the info-level line like Rust. The three `downloads_*` tests: changes 1 and 2. `test_ephemeral_resources_open_and_close`: `adastra_exterra_ephemeral_test` (local 2.8.0, a separate program). |
| `exterra/src/tests/migrate.rs` | `adastra_exterra_migrate_test` |
| `exterra/testgen/tests/generated.rs` | `adastra_exterra_gen_test`, `adastra_exterra_migrated_test` |
| examples' `#[cfg(test)]` | `adastra_example_*_test` |

Rust tests that assert generated Rust source text (`codegen_escapes_keywords…`, migrate `has(code, …)`)
assert the generated names / AST tokens instead; the migrate golden module pins the exact output.

## Fixed differences (2026-12-28/29 review)

Earlier deviations that now match Rust: exterra's apply decodes the returned state and then combines it with the
diagnostic error in Rust's order (`apply_change`), provider states are msgpack bytes decoded like rmpv (no invented
JSON `DynamicValue` path), provider schemas are converted per type when
first used, exterra meta definitions carry their own names, msgpack/base64 error texts, Rust `Debug` string escapes
from the pinned `printable.rs`/`unicode_data.rs` tables (`adastra_exterra_rust_unicode`), typed descriptors are
values (`adastra_typed_model`) instead of JSON text, one option/ephemeral factory (`adastra_option`,
`adastra_ephemeral`) instead of per-type copies, migrate `${}` and version-pin trimming, `fixup.import_`/`import_with`
with Rust's `Outcome` shape.

## Accepted improvements

- One value type replaces both Rust's `Value` and serde_json's `Json` (one representation per type), so indexing a
  non-object mutably always panics with `Value`'s "cannot index <Debug> by key"; Rust's tests that index a `Json`
  would panic with serde_json's "cannot access key \"k\" in JSON <kind>" instead. Accepted by the user (2026-12-29)
  as an improvement: one consistent message, no behaviour depends on the other text.

## Known residual differences (documented)

- Debug-formatted texts (`{:?}`) are hand-written: `outcome_debug_text`/`created_debug_text` ("returned an outcome of
  another kind"), `plan_text` ("act on N with plan …", the variant names without payload fields other than `dirty`),
  `value.debug_quote` (string Debug, also inside `value.debug_text`; escapes `"`, `\`, `\n`, `\r`, `\t` and control characters as `\u{..}`, but not the
  other characters Rust's `char::escape_debug` escapes), and the "cannot set … that are not a map" panic prints the
  target with `value.text` instead of the `Expr` Debug form.
- Other known text differences: JSON syntax errors in a stored state ("malformed json", "unexpected end of json",
  "trailing characters after the json value", …) are the port parser's texts without serde_json's "at line L column C".
- The session's "Error decoding resource state"/"Error decoding planned state"/"Additionally, decoding the returned
  state failed" paths are ported but untested: they need a provider that returns malformed msgpack, and there is no
  fake provider (the port has the client side of go-plugin/TLS/h2/gRPC only).
- `took` durations round half-up at tenths of the elapsed nanoseconds where Rust's `{:.1}` rounds the exact binary
  `f64` of `as_secs_f64()`.
- `is_terminal` is Linux-only (`/proc/self/fd`).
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
  `node.never_outer()`), and the engine's `AdastraAlignEq` (`AdastraJsonEq`, `AdastraPartialEq` over the compared
  lists).
