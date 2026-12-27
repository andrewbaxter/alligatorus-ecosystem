# adastra port plan (2026-12-23)

One project `code/adastra/`. Two halves: `exterra` (llvm x86_64 CLI, owns the provider protocol) and `adastra`
(jvm library: graph, state, plan/apply, dynamic resource types). Decisions in memory `project_adastra_port`.

**Superseded.** This plan and its status entries describe the first design (an llvm `exterra` CLI driven over JSON
lines, a compile-time `adastra.atz` DSL, a generic engine over embedded graph/schema JSON). None of its modules
(`adastra.atz`, `adastra_resources.atz`, `process.atz`, `hpack.atz`, `grpc.atz`, `plugin.atz`, `exterra.atz`,
`jsonv.atz`, `msgpack.atz`, `proto_access.atz`, `test_providers.atz`, `gcp_provider.atz`) or tests (`adastra_e2e`,
`adastra_tls`, `adastra_gcp`, …) exist any more; `proto.atz`, `tfplugin.atz` and `jv.atz` remain. The code is now the
faithful port of the Rust crates on the JVM described in `docs/adastra-port-inventory.md`: the exterra crate is ported
natively (go-plugin AutoMTLS with `PLUGIN_CLIENT_CERT` and `PLUGIN_PROTOCOL_VERSIONS=6,5`, one multiplexed HTTP/2
connection per provider, protobuf field numbers per protocol from the `.proto` descriptors including map-entry
messages), test providers are null 3.2.4 / local 2.5.3 and google 8.12.0 for the examples (the Rust lock), and custom
resources are `custom.register` bundles (change 6 of the inventory). The protocol facts below (handshake without
`PLUGIN_CLIENT_CERT` = plaintext h2c, pinned versions) describe that first design only.

## Protocol facts (verified 2026-12-23)

- Providers: `releases.hashicorp.com/terraform-provider-<n>/<v>/terraform-provider-<n>_<v>_linux_amd64.zip`
  (zip: `LICENSE.txt` + `terraform-provider-<n>_v<v>_x5`). Pinned test providers:
  - null 3.3.2 `d2855b922ea345dbd89ea287e4c6c4757e38bc0aaffeb2b79aa0b8004f9c53ff`
  - random 3.9.1 `60b4f8a8ef18f52bf8e19215229dae408bee732825964092db7c989fd2de4097`
  - local 2.9.1 `a8ea1c155bd5e0d695a28d3c0e2f542de8844e1791ea021f015a3f08e1c059e1`
- Handshake: env `TF_PLUGIN_MAGIC_COOKIE=d602bf8f470bc67ca7faa0386276bbdd4330efaf76d1a219cb4d6991ca9872b2`,
  `PLUGIN_PROTOCOL_VERSIONS=5,6`, `PLUGIN_UNIX_SOCKET_DIR=<dir>`; no `PLUGIN_CLIENT_CERT` → plaintext h2c.
  Provider prints `1|5|unix|<socket path>|grpc|` on stdout (all three test providers choose protocol **5**).
  SIGINT ignored by go-plugin; stop = `Stop`/`StopProvider` rpc then SIGKILL.
- Protos pinned at terraform-plugin-go `3f479eb2c2acadd1540fd6dc26cb99f34de90f36`:
  `tfprotov5/internal/tfplugin5/tfplugin5.proto` sha256 `3d9975526164cce8479755469220d54e7400e461b24a21997ccccef79e3f1e90`,
  `tfprotov6/internal/tfplugin6/tfplugin6.proto` sha256 `412d678e0cc8c90e46e1c5eb87508008cdd677e0daec647ada5e8e08abd52a39`.
  proto3; features used: nested messages, enums, repeated, optional, oneof, map<string,T>, `[deprecated=true]`,
  `reserved`, `import google/protobuf/timestamp.proto` (Timestamp = int64 seconds=1, int32 nanos=2), streams.
  v5 vs v6 rpc names: GetSchema/GetProviderSchema, PrepareProviderConfig/ValidateProviderConfig,
  ValidateResourceTypeConfig/ValidateResourceConfig, ValidateDataSourceConfig/ValidateDataResourceConfig,
  Configure/ConfigureProvider, Stop/StopProvider. v5 Attribute lacks `nested_type` (v6 field 10) and has
  write_only=10/deprecation_message=11 (v6: 11/12). gRPC path = `/tfplugin5.Provider/<rpc>`.
- cty msgpack: null=nil, bool, number = int64 if exact else float64 if exact else decimal string, string,
  list/set/tuple = array, map/object = map (object attrs sorted), DynamicPseudoType = [type-json bin, value],
  unknown = `d4 00 00` (fixext1 type 0), refined unknown = ext type 12 with map {1 nullness,2 string prefix,
  3/4 number min/max [n,inclusive], 5/6 length min/max}. Decoding needs the cty type.
- cty type JSON (`Attribute.type` bytes): `"string"|"number"|"bool"|"dynamic"`, `["list",T]`, `["set",T]`,
  `["map",T]`, `["object",{a:T},[optional…]?]`, `["tuple",[T…]]` (verify against null provider schema).

## Steps

1. **protobuf** (`code/adastra/proto_*.atz`): proto3 text parser at const eval → descriptor records; wire
   layer with inarybay (varint tag stream: `remaining_array` of {varint tag, enum_ on wire type → varint |
   fixed 8 | sized(varint len) remaining_bytes | fixed 4}); generated message types (themodel) + fold/unfold
   from the field stream, maps = repeated entry messages, oneof = union, enums = ints. Tests: dynamic +
   llvm round trips on hand-built messages from tfplugin6 (GetProviderSchema.Response subset).
2. **msgpack** (inarybay): type-byte dispatch enum, recursive procedure for arrays/maps, ext types. cty
   value model {null, unknown(refinements), bool, number, string, list, map, object…} typed by cty type.
3. **HTTP/2 client + HPACK + gRPC** on llvm over the uv executor + AF_UNIX socket: preface, SETTINGS,
   one stream per unary call (HEADERS literal-no-index + DATA with 5-byte prefix, END_STREAM), HPACK decoder
   with dynamic table for responses, trailers `grpc-status`/`grpc-message`. Test against a local
   fixture: the null provider itself (`GetSchema`) — run-mode test with the provider zip opened by URL+hash.
4. **exterra CLI**: `exterra schema --provider <path>` → JSON on stdout (both protocols, normalized to one
   JSON shape); `exterra session --provider <path>` JSON-lines: configure, validate, plan, apply, read,
   import, stop. Values as JSON with `{"$unknown":true}` marker.
5. **adastra compile-time**: `provider({url, hash})` opens the zip, extracts, builds exterra (llvm app),
   `exec`s `schema`, parses JSON → dynamic record types per resource/data source (cty→language types,
   computed → Output<T>), node constructors.
6. **adastra runtime (jvm)**: graph (nodes, strong/weak deps, roots), state (local JSON file), diff/plan/apply/
   refresh, exterra subprocess via JDK host APIs (ProcessBuilder, pipes); tests with null/random/local.
7. Later: custom resources via relocatable units in state; credentials manifest; IaaS deps.

## Status 2026-12-23 (end of day)

Done (eco branch `adastra`, 10 tests in `tests/adastra`): steps 1-4 of the plan with a generic protobuf wire tree
instead of per-message codegen (`proto.atz` descriptors supply field numbers by name; `proto_access.atz` reads the
tree), `process.atz`, `hpack.atz`, `grpc.atz` (blocking HTTP/2), `plugin.atz`, `exterra.atz` (schema + session),
`jsonv.atz`/`msgpack.atz`, `json_java.atz`. Session protocol: one JSON object per line in, one per line out; see
`.work/gen_exterra_session.py` for the request/response shapes. Not done: steps 5-7 (compile-time provider types,
jvm runtime, custom resources / credentials manifest).

## Status 2026-12-23 (night): steps 5 and 6 landed as a vertical slice

- `adastra.atz` (compile time): `provider(archive)` (in its own module: imported values are constants), `program(())`,
  `use({program, name, provider})`, `resource({program, id, provider, type, config})` (config keys/required/cty types
  checked against the schema at compile time; `adastra.ref(node, "attr")` for cross-node references),
  `app(program)` → jar. `adastra_engine.atz` (java): generic engine over the embedded graph + schema JSON.
- Generated program CLI: `plan|apply|destroy|refresh STATE_FILE EXTERRA_PATH name=PROVIDER_PATH ...`.
- Tests: `adastra_e2e` (null provider lifecycle), `adastra_fail_type`, `adastra_fail_attribute`.
- Next: embed exterra and provider binaries in the jar (M2), provider configuration, data sources, typed outputs,
  random/local coverage; later credentials manifest and custom resources.

## Status 2026-12-24 (early): binaries embedded, provider configs, data sources, typed refs, three providers

- `adastra.app` is a const function. It assembles a marker class `adastra/Resources` (jvm_assembler), packs it with the
  exterra binary and every provider binary into a resource jar (jvm_jar), loads that jar with `java.jar` and references
  the marker from the program so the jar ships with it. `adastra_resources.atz` (java) copies a resource to an
  executable temporary file at startup; `adastra_engine.run` materializes exterra and the providers itself. Generated
  CLI: `java -jar app.jar plan|apply|destroy|refresh STATE_FILE`.
- `adastra.use({program, name, provider, config?})`: provider configuration checked against the provider schema block
  (shared `encode_block`), emitted in the graph as `provider_configs`; the engine resolves references in it against the
  state before configuring and refuses configs that still depend on unapplied resources.
- `adastra.data({program, id, provider, type, config})`: data-source nodes (shared `node` builder with `resource`,
  `kind` in the graph). Engine: read during plan/apply when the config is known (`read deferred` otherwise),
  re-read on refresh, `forget` on destroy; stored in the state with `kind: "data"` so refs resolve uniformly.
- Typed references: `adastra.ref(node, "attr")` returns a self-typed constant object (`ref_o`: type/identity/bind/ref
  aspects, the pattern of `java jar`) carrying node, attribute and the attribute's cty type; `ref` checks the attribute
  exists, `encode` checks cty compatibility with the destination (`cty_accepts`). The `$ref:` string convention is gone.
  Node constants are `{id, program}`; program state keeps `node_blocks`/`node_types`.
- `test_providers.atz` pins null 3.3.2, random 3.9.1, local 2.9.1 (URL + sha256); `adastra_random_local` drives
  random_id -> local_file. 20 tests in `tests/adastra`, dups budget and check clean.
- Not done: nested block types in configs (block_types are accepted by name but not typed), credentials manifest
  (deferred by the user), custom resources via relocatable units, cloud providers, merge to master / full suite.

## Status 2026-12-24 (later): custom resources stored with the state, nested block types, tls provider

- **Custom resources** (`adastra.custom({program, name, attributes, create, read, update, delete})`): the four functions are
  java-target functions typed `adastra.create_type` etc. (over `adastra.value` JSON values, throwing
  `adastra.failure_type`); they must come from an imported module (a const function only consumes constants). `attributes`
  declares the resource's block (cty type as a constant: `"string"`, `("list", "string")`, …; `required`/`optional`/
  `computed` flags). The definition is compiled into a **relocatable bundle**: `java_module.bundle` (new in the java target,
  beside the shared `package` that `app` now uses) compiles an entry function `entry(op, first, second) -> string`
  (JSON envelope `{"ok":true,"value":…}` / `{"ok":false,"error":…}`) and packs it with everything it reaches into class
  entries; adastra turns them into a jar (`adastra/custom/<name>` in the resource jar). The resource is used like a
  provider type: `adastra.resource({program, id, provider: "<name>", type: "<name>", config})` (graph kind `custom`).
- **Runtime** (`adastra_custom.atz`): a bundle is loaded in a `URLClassLoader` with a null parent (isolated from the app's
  own classes, only the JDK visible) and called by reflection; its SHA-256 (hex) names it. On create/update the engine
  stores the bundle (base64) under `code[<hash>]` in the state document and the resource record carries `code: <hash>`;
  destroy and refresh of an entry load the bundle **from the state**, so a program that no longer defines the resource
  (or defines it differently) still destroys it with the code that created it. Unreferenced code is pruned. State
  document: `{"resources": {...}, "code": {...}}`.
- **Nested block types**: compile time `encode_nested` (single/group = record, list/set = tuple of records with
  `min_items`/`max_items`, map = record of records; nested blocks with `min_items > 0` are required);
  `adastra.ref(node, "<block>")` resolves nested blocks to `["list"|"set"|"map", ["object", {...}]]` (`jv.text` added for
  this). Runtime `complete_nested`/`proposed_nested` complete and propose recursively (absent list/set blocks are
  `[]`, absent maps `{}`; set elements correlate with prior elements by their non-computed attributes); provider
  configs are completed against the provider block too (the tls provider's `proxy` block made that necessary).
- **Coercion**: referenced values are coerced to the destination cty type at runtime (`coerce`: number/bool -> string,
  element-wise for list/set/tuple/map/object), matching the compile-time `cty_accepts`.
- Provider pins add **tls 4.1.0** (`2fb9fe7a…faa8`); tests: `adastra_custom_test` (custom text_file resource: plan,
  apply, no change, drift -> `gone`, re-create, destroy from a program without the definition), `adastra_tls`
  (tls_private_key -> tls_self_signed_cert with a `subject` block), build_fail `adastra_fail_custom_data`,
  `adastra_fail_nested_type`. Group: 24 tests.

## Status 2026-12-24 (cloud provider attempt)

- exterra now passes its own environment through to the provider (`process.environment_inherit`, read from
  `/proc/self/environ`; the plugin variables, PATH and HOME override inherited ones). Without this the google provider
  could not find CA certificates (`SSL_CERT_FILE` is how NixOS points at them).
- Graph and schema texts travel as jar resources `adastra/graph` and `adastra/schemas` (the google schema is 8 MB; a
  JVM string constant stops at 64 KB).
- `proposed_new` follows Terraform's ProposedNew: a computed attribute with a null config keeps the prior value
  (null on create); marking computed attributes unknown is the provider's job. The old "null -> unknown" made the
  google provider panic (`setLabelsFields`: nil map from an unknown `effective_labels`). Custom resources, where
  adastra is the provider, mark their computed nulls unknown in the plan (`plan_unknowns`).
- `gcp_provider.atz` pins google 6.14.1 and reads `gcp-testing-key.json` from the compiler checkout root (outside the
  repo); `adastra_gcp` drives random_id -> google_storage_bucket -> google_storage_bucket_object with destroy. BLOCKED:
  Google's token endpoint rejects the key (`invalid_grant: account not found` for
  testing-editor@testing-513313.iam.gserviceaccount.com), reproduced outside adastra with a plain JWT exchange. The
  `.att` is not committed until the account works.
- Resolved 2026-12-24: the user switched the test to the credentials the environment provides (`GOOGLE_APPLICATION_CREDENTIALS`,
  project `global-513313`), which reach the provider through the environment passthrough; the provider config carries
  only `region`. That account is read-only (no `*.create` permissions), so `adastra_gcp` exercises the google provider
  with the data sources `google_project` and `google_client_config` feeding a null_resource (plan, apply, no change,
  refresh, destroy). Nothing is created in the cloud; the bucket lifecycle needs an account with
  `storage.buckets.create`. 25 tests in the group.
- 2026-12-24: the environment account can write in project `testing-513313` (Pub/Sub create/get/update/delete, bucket
  create/delete but no bucket get or object create). `adastra_gcp_pubsub` creates random_id -> google_pubsub_topic ->
  google_pubsub_subscription (nested `expiration_policy` block) there, applies, refreshes and destroys; verified with
  gcloud that no topic or subscription remains. A first attempt left one topic behind after a 400 on the subscription
  (retention > ttl); deleted by hand. 26 tests in the group; the two gcp tests need the environment's credentials.
