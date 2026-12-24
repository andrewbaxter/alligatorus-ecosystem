# adastra rework conventions (2026-12-24)

Working rules for converting the remaining `code/adastra` modules to the type model decided in
`docs/adastra-review-2026-12-24.md`. The converted core (value, node, resource, report, state, store, render,
observe, typed, bundle, engine, fixup, sanitize, test_kit, app) is the reference; read the `.scratch/<module>.txt`
sources of those modules for the exact API before converting a dependent module.

## Workflow

- Sources are `ecosystem/.scratch/<module>.txt`; the module is `ecosystem/code/adastra/<module>.atz`.
  Convert: `python3 /mnt/home-dev/r/alligs/allig3/.work/atxt.py json .scratch/X.txt | ../tools/merman-tool set code/adastra/X.atz '#.'`
  (run from the ecosystem worktree `/mnt/home-dev/r/alligs/allig3/.work/compiler-adastra/ecosystem`).
- Build one module: `PATH=/mnt/home-dev/.cargo_target/release:$PATH TMPDIR=/mnt/home-dev/r/alligs/allig3/.work/tmp ALLIG_CACHE_DIR=/mnt/home-dev/r/alligs/allig3/.work/tmp/cache_<yourname> ../tools/at build code/adastra/X.atz > /tmp/X.out 2>/tmp/X.err; ../tools/merman-tool errors < /tmp/X.out`.
  Use your own `ALLIG_CACHE_DIR` (never share one with another agent). One `at` command at a time per cache.
- Test: `... ../tools/at test tests/adastra/X_test.att` (same env). `at test` caches program output: use a fresh
  `ALLIG_CACHE_DIR` after changing modules. Expected files `tests/adastra/*.expected` are the oracle; do not edit
  them unless the Rust reference (`/mnt/home-dev/r/alligs/allig3/.work/adastra-src/source`, `cargo test -p adastra --offline`)
  shows the old text was wrong.
- Binary operators must be fully parenthesized; `X and match ...` is a parse error (wrap in `if`/parens). A `seq{}`
  yields a value only through `return`/`return@label`. Method bodies of `java.implementation_method` are `stage seq{...}`.

## Type-model rules

1. No `*_present: bool` + value pairs. Every Rust `Option<T>` is a tagged union `{some: T, none: unit}` declared once
   per element type (reuse the existing one: `value.option_type` (Value), `value.string_option_type`,
   `value.long_option_type`, `value.int_option_type`, `value.bool_option_type`, `value.list_option_type`,
   `value.map_option_type`, `value.hash_option_type`, `value.number_option_type`, `node.policy_option_type`,
   `node.inline_option_type`, `node.implementation_option_type`, `node.apply_error_option_type`,
   `node.observed_option_type`, `node.view_option_type`, `node.prior_option_type`, `state.instance_option_type`,
   `state.node_state_option_type`, `state.expansion_option_type`, `state.redaction_option_type`,
   `observe.intent_option_type`, `engine.checkpoint_option_type`, `engine.atomic_option_type`,
   `engine.scope_option_type`, `app.format_option_type`, `store.bytes_option_type`, `resource.*_option_type` aliases).
   Constructors: `(lower value.some)(v)`, `(lower value.none)()`, `(lower value.string_some)(s)`, …
   Read with `match x as y { some => ..., none => ... }`.
2. No string discriminators. Every Rust enum is a `java.tagged_declare` union matched with `match`; unit variants are
   called as `(lower node.policy_inert)()`. Decoding a serialized discriminator from JSON (`"kind": "create"`) is the
   only place string compares remain (`node.need_string` + `eq` + a final `node.corrupt_error("unknown variant …")`).
3. `value` API: `value.get(v, key)` → `value.option_type`; `value.at`, `value.step`, `value.marker_on_path` likewise.
   `value.as_str/as_bool/as_long/as_number/as_array/as_object/expired_of/redacted_of` → options.
   `value.string_of/bool_of/long_of/items/entries` no longer exist. Numbers: `value.number_type` union
   `{uint: long (unsigned bits), int: long, float: double}`; `value.number(n)` builds the Value, `value.number_from_text`,
   `value.number_of_long/of_double`, `value.number_text`, `value.of_int/of_long/of_double` unchanged.
   Redacted: `value.redacted(hash_option)` — `(lower value.redacted)((lower value.hash_none)())` for the plain marker,
   `(lower value.hash_some)(h)` for a hashed one; `value.redacted_hash` is gone.
4. `node`: errors are `node.apply_error_type` (exception with one field `error: node.apply_error_kind_type`), built with
   `node.error_of(kind)` / thrown with `node.fail(kind)`; kinds `node.ae_*` (cancelled, corrupt(string), cycle(list),
   duplicate_type, failures{blocked, errors}, invalid, looping{count,node}, no_policy{node,path}, not_a_resource,
   op{action, descriptor, node, source}, output_missing{node,path}, protected, reference_cycle(list), sanitized,
   stalled(list), unknown_type, version{found,supported}). Text: `node.apply_error_text(e)`. `node.corrupt(msg)` /
   `node.invalid(msg)` throw; `node.corrupt_error(msg)` builds. Op errors: `node.op_error_type` exception with
   `error: node.op_error_kind_type` (`oe_failed/oe_partial{created,error}/oe_requires_replace/oe_unsupported`);
   `resource.op_failed/op_unsupported/op_requires_replace/op_partial(created, msg)` build the exception,
   `resource.op_error_text(e)` renders it. Ops: `node.op_type` (`op_create/op_delete/op_expand/op_fetch/op_import/
   op_refresh/op_update`, `node.op_text`). Policies: `node.policy_type` + `node.policy_option_type`;
   `node.schema_input(schema, pattern, policy_type)`; overrides `{path, policy: option, sensitive: bool option}`;
   schema entries `node.schema_input_type {pattern, attrs: {policy option, sensitive}}` /
   `node.schema_output_type {pattern, attrs: {expiring, sensitive}}` (`to_schema_input`/`to_schema_output`).
   Inline: `node.inline_type {implementation: implementation_option_type, schema, bundle: value.option_type}`,
   `def.inline: node.inline_option_type` (`inline_some`/`inline_none`). `node.need(v, key)`, `need_string/need_bool/
   need_long/need_array/need_object` throw corrupt. `node.nid_check` → string option.
5. Interfaces replace records of function values. `resource.resource_type` (= `node.resource_object`) has methods
   `create(ctx, inputs)`, `delete(ctx, view, params)`, `fetch(ctx, view)`, `import_(ctx, id)`,
   `plan(ctx, prior_option, inputs)`, `refresh(ctx, view) → observed_option`, `schema()`, `update(ctx, view, inputs)`;
   `resource.expander_type` has `expand(ctx, inputs)`, `schema()`. Implement with
   `let impl = java.implementation_declare({name, object: resource.resource_type, inner: my_record_type});`
   `let new_impl = java.implementation_new({type: impl});` (declare `new_impl` right after the declare so method
   bodies can use it) then one `java.implementation_method({implementation: impl, name: "create", parameters: ("ctx", "inputs"), body: stage seq{ ... inner.field ... }})`
   per method — bodies may call module functions with `(lower f)(...)`. Defaults: `resource.default_plan(ty, ctx, prior, inputs)`
   (pass `(lower new_impl)(inner)` as `ty`), `default_refresh(view)`, `default_fetch(view)`, `default_import()`.
   The log handler is `observe.log_type` with `event(event, in_progress)` (`observe.log_silent()`,
   `observe.log_stderr()`, `observe.collect_log(c)`); `engine.checkpoint_type` has `record(state)`.
   `typed`: `typed.resource_iface` (create/delete/fetch/import_/refresh/update over decoded values) wrapped by
   `typed.typed_type {type_id, inputs, outputs, provider_state, delete_params, resource}` → `typed.typed_resource(typed)`;
   `typed.expand_iface` + `typed.typed_expander_type {type_id, inputs, outputs, expander}`.
6. Observe events: `started/failed {action: node.op_type, instance: long option}`, `replace_intent {forced, reason: string option}`.
   Report: `change {after: value option, before: value option, path, sensitive}`, `create_action.replaces: long option`,
   `report.closure_type` (`closure_exact/dependencies/dependents`). Render: `render.kind_type`
   (`(lower render.kind_create)()` …), `render.who(node, descriptor, instance_option)`.
7. State: `instance {def, expansion: expansion_option_type {outputs, roots}, generation, id, inputs, outputs, partial,
   provider_state, refs}`, `instance_ref.instance: long option`, `node_state.last_inputs: value option`,
   `state {next_instance, nodes, redaction: redaction_option_type {salt}, salt: string option, types, version}`;
   `state.state_current/ns_current/ns_instance/ns_take_*` → `instance_option_type`; `state.state_node` → node_state option.
   Store: `store.store_error_type {error: store_error_kind_type (conflict | corrupt(apply_error) | locked(string) | storage(string))}`,
   `store.revision_type = value.string_option_type`.
8. Engine: `engine.options_type {cancel: atomic option, checkpoint: checkpoint option, log, parallelism, protect, replace, scope: scope option}`,
   `engine.outcome_type {error: apply_error option, report, state}`, `refresh_outcome_type` likewise,
   `engine.plan_type`, `engine.error_text = node.apply_error_text`; `engine.error_of` is gone (use `node.error_of`).
   App: `app.command_type` union (`command_apply/destroy/diff/refresh({format: format option})`,
   `command_render_diff({format, plan})`, `command_unlock()`), `app.format_type`, `app.app_error_type {error: app_error_kind_type}`
   (apply | failed{count} | plan{path, source} | saved{fallback, source} | store | unsaved{attempts, source} | usage(string)).
9. Where the port still compares strings that the Rust code models as enums, make a union. Where a record carries an
   untyped `object_type` + cast for something Rust types, type it. Keep texts, hashes, orderings and state JSON exactly
   as they are (they are oracle-checked); only the in-memory representation changes.

10. Typed fields (review item 4): the describe/generate step declares one `<Shape>Field {field: node.field_type}` record per
    distinct member type (`StringField`, `OptionStringField`, `ListStringField`, `OptionListStringField`,
    `MapStringField`, `<Record>Field`, `OptionList<Record>Field`, …; the camel name is the model type with
    `Option`/`List`/`Map` prefixes, the snake form is `option_list_string`), plus the Rust generic impls made explicit:
    `option_<x>_of(f: XField) → OptionXField` (`From<Field<T>> for Field<Option<T>>`), `option_<x>_required(f) → XField`
    (`Field::required`), `list_<x>_add(items, item: XField) → list`, `list_<x>_field(items) → ListXField`,
    `map_<x>_put(items, key, item)`, `map_<x>_field(items)`. `Build<Rec>` required members and every `<snake>_set_<key>`
    setter take the member's exact shape; `<rec>_field(input) → <Rec>Field`; `<refs>_<ident>` ref accessors return the
    member shape with nested options collapsed to one; literal fields are `({field: (lower node.field_lit)(v)} as lower
    gen.XField)` (Rust `Field::lit`, a blind cast), untyped core is read with `.field`. `node.field_type` stays the
    untyped core (inline-node args, `typed.inline_arg`, `node.field_strong/weak/replace` wrapped into the shape at use).
11. Ownership (review item 5): `state.state_owned` (`destructor.local(state_type).type`), `state.state_mut`/`state_ref`
    (`lifetimes` borrows), same for `store.loaded_owned`, `engine.engine_owned/engine_mut/engine_ref`. Rules learned on
    the JVM: an owned value cannot be moved out of a record field, so the engine record has no `state` field and every
    engine function takes `(engine: engine_mut|engine_ref, st: state_mut|state_ref, …)`; outcomes carry no `state`
    (the caller's `st` is the state); owned locals are returned with `x.move()`; owned temporaries are bound before
    being passed (`let r = (lower t.reload)(st); f(r)`); primitive fields read out of an owned/borrowed record are
    copy-cast (`(st.next_instance as lower java.long)`), object fields are cast to their type before a host call
    (`(st.types as lower value.map_type)`); `mut` is used exactly where Rust takes `&mut` (alloc, salt, rename, merge,
    import, run), `ref` elsewhere. Host collections inside the records are not tracked by the borrow checker (documented
    gap: a `ref` holder can still mutate a map it reads). `readonly.type(T)` wraps `node.view_type`, `node.prior_type`,
    `node.valid_graph_type` (construct the `*_record_type`, then cast to the readonly type). `readonly.sealed` is not used:
    sealing is a per-binding static state and the port's build-then-freeze values (validated graph, loaded state, plan)
    cross function boundaries as values, so they are either readonly views or owned storage.
12. Coroutines (review item 6): `java.coroutine_declare({name, parameters, type})` returns `{frame_type, init, resume,
    destroy, result, new, await, yield, type, …}` with the llvm contract (`resume → bool`, `result` read once, `await`
    loops resume/suspend); `java.coroutine_implementation({coroutine, body})` supplies the body (`java.suspend` inside
    it, `(lower c.await)(frame)` to await another frame). `c.yield(core)` suspends the frame whose core is passed from
    any code running on that frame's thread (the nested-call form of `suspend`; the core is `frame.core`). Frames are
    virtual threads with a semaphore handshake (`CoroutineCore`); `destroy` of a suspended frame throws an internal
    `CoroutineCancel` at the suspension point so the compiler's drop landings run, then joins. `executor_java` runs sets
    of frames (`set_new/spawn/count/run_next/destroy_all`) and models Rust's IO awaits: `executor.io_type` is
    `framed {set, core, yield} | direct`, `executor.run_io(io, call_handle)` runs the call on its own virtual thread
    while the frame yields until it completes (`direct` = call inline, used outside an executor). The engine's jobs are
    coroutines on that executor (`adastra_job`, body = `run_job` inline, so synchronous ops complete in launch order
    exactly like `FuturesUnordered` on one task); `resource.context_type.io` carries the job's `io` (port-internal
    field; `io_direct()` in contexts built outside the engine), the test kit's gated/latency waits and every exterra
    provider call (`io_create/io_delete/…`, `io_provider_of` in `adastra_exterra`) go through `run_io`. The
    completion-service executor and the `jdk.virtualThreadScheduler.parallelism` property are gone.

## Mechanics learned

- `java.members` for a `java.object` must be declared in the module that declares the object (members do not travel
  through re-exports). Records used as `inner` may be empty (`{}`).
- Options of host class types, function types and interface types are all fine as variant payloads.
- `(lower x)` of a module function inside an implementation method body works only with the
  `implementation_declare`/`implementation_method` API (the one-shot `java.implementation` is const-evaluated and
  cannot see module functions).
- A JVM function whose owned local returns early needed the compiler's `blocksSplice` to skip the landing when the
  preceding code already ended control (ConstEval.java, `reachable` parameter); owned parameters are dropped by the
  java target at function end (`lower` appends `drop_scope(fork:false)`); writes through `mut` borrows of record
  fields need `take_fields` to mark `place: true`.
- The examples were retyped by `.scratch/tools/typed_examples.py` (AST rewrite over the
  dumped provider models, the probe source `.scratch/probe/model_dump.txt` logs `providers.X.model()`).
