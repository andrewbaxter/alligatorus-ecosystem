# adastra rework conventions (2026-12-24, updated 2026-12-29)

Working rules for converting the remaining `code/adastra` modules to the type model decided in
`docs/adastra-review-2026-12-24.md`. The converted core (value, node, resource, report, state, store, render,
observe, typed, bundle, engine, fixup, sanitize, test_kit, app) is the reference; read those modules
(`merman-tool get FILE REF --sexpr`) for the exact API before converting a dependent module.

## Workflow

- The modules are the source: read and edit `code/adastra/<module>.atz` with `merman-tool` (`--sexpr` for reading
  and writing statements), one statement at a time; never rewrite a whole module.
- Build one module: `PATH=/mnt/home-dev/.cargo_target/release:$PATH TMPDIR=/mnt/home-dev/r/alligs/allig3/.work/tmp ALLIG_CACHE_DIR=/mnt/home-dev/r/alligs/allig3/.work/tmp/cache_<yourname> ../tools/at build code/adastra/X.atz 2>/tmp/X.err` (stdout: the errors with their context).
  Use your own `ALLIG_CACHE_DIR` (never share one with another agent). One `at` command at a time per cache.
- Test: `... ../tools/at test tests/adastra/X_test.att` (same env). `at test` caches program output: use a fresh
  `ALLIG_CACHE_DIR` after changing modules. Expected files `tests/adastra/*.expected` are the oracle; do not edit
  them unless the Rust reference (`/mnt/home-dev/r/alligs/allig3/.work/adastra-src/source`, `cargo test -p adastra --offline`)
  shows the old text was wrong.
- Binary operators must be fully parenthesized; `X and match ...` is a parse error (wrap in `if`/parens). A `seq{}`
  yields a value only through `return`/`return@label`. Method bodies of `java.implementation_method` are `stage seq{...}`.

## Type-model rules

1. No `*_present: bool` + value pairs. Every Rust `Option<T>` is a tagged union `{some: T, none: unit}`, ONE per
   element type, made by the factory in `adastra_option.atz`: `X_option = option.declare({name: "AdastraXOption",
   some: x_type})` → `{type, some, none}` (staged `java.tagged_declare` + `tagged_implementation` + the two
   `java.variant`s; never hand-write the four statements). Declare it in the module that declares the element type,
   use it there as `X_option.type` / `X_option.some` / `X_option.none`, and export the keys `X_option_type`, `X_some`,
   `X_none`. Before declaring, reuse the one that exists for the element type (two declarations of an option of the
   same element type are two types): `value.option_type` (Value), `value.string_option_type` (also Rust hashes:
   `value.string_some/none`), `value.long_option_type`, `value.int_option_type`, `value.bool_option_type`,
   `value.list_option_type` (raw host lists), `value.string_list_option_type` (`value.string_list`), `node.nid_option_type`
   (NodeIds, `AdastraNidOption`), `value.array_option_type`/`object_option_type` (typed payloads), `value.number_option_type`, `value.redacted_option_type`, `node.policy_option_type`,
   `node.implementation_option_type`, `node.apply_error_option_type`, `node.observed_option_type`,
   `node.view_option_type`, `node.prior_option_type`, `node.duration_option_type`, `state.instance_option_type`,
   `state.node_state_option_type`, `state.expansion_option_type`, `state.redaction_option_type`,
   `observe.intent_option_type`, `observe.line_option_type`, `engine.checkpoint_option_type`,
   `engine.atomic_option_type`, `engine.scope_option_type`, `app.format_option_type`, `store.bytes_option_type`,
   `resource.*_option_type` aliases). Constructors: `(lower value.some)(v)`, `(lower value.none)()`,
   `(lower value.string_some)(s)`, … Read with `match x as y { some => ..., none => ... }`.
   Ephemeral values (`Ephemeral<T>`: the first value seen, or "not the first") follow the same shape with
   `adastra_ephemeral.atz`: `ephemeral.declare({name, first: x_type})` → `{type, first, nonfirst}`; the typed layer's
   seven runtime representations are `typed.ephemeral_<rep>_type/_first/_nonfirst` (declared in
   `adastra_typed_convert.atz`).
   Collections: the port uses the typed JVM collections of the java target (`java.list{element}`, `java.map{key,
   value}` (TreeMap, typed `SortedMap`), `java.set{element}` (TreeSet), constructors `java.list_new{element}` /
   `map_new{key, value}` / `set_new{element}` / `map_new_with` / `set_new_with` with a comparator; snake-case methods
   `xs.size ()`, `m.contains_key k`; `m.get k` returns `java.option{some: V}` matched some/none; `foreach` over a list,
   set or iterator, over a map's `keys ()` / `values ()` / `entries ()`; primitive elements box). No `java.cast` per
   element read and no `to_object` per write. Every module is converted (value payloads `value.value_list`/
   `value_map`, NodeIds `value.string_list`, engine maps/stacks/item sets, typed `t_list`/`t_map`); what stays a raw
   host object (tuples as `Object[]`, comparators, host APIs that take `java/util/List`) is cast ONCE at that boundary.
   Details: `.claude/handovers/jvm-typed-collections.md`, tests `tests/jvm/java_collections_*`.
2. No string discriminators. Every Rust enum is a `java.tagged_declare` union matched with `match`; unit variants are
   called as `(lower node.policy_inert)()`. Decoding a serialized discriminator from JSON (`"kind": "create"`) is the
   only place string compares remain (`node.need_string` + `eq` + a final `node.corrupt_error("unknown variant …")`).
3. `value` API: `value.get(v, key)` → `value.option_type`; `value.at`, `value.step`, `value.marker_on_path` likewise.
   `value.as_str/as_bool/as_long/as_number/as_array/as_object/expired_of/redacted_of` → options.
   `value.string_of/bool_of/long_of/items/entries` no longer exist. Numbers: `value.number_type` union
   `{uint: long (unsigned bits), int: long, float: double}`; `value.number(n)` builds the Value, `value.number_from_text`,
   `value.number_of_long/of_double`, `value.number_text`, `value.of_int/of_long/of_double` unchanged.
   Redacted: `value.redacted(string_option)` — `(lower value.redacted)((lower value.string_none)())` for the plain
   marker, `(lower value.string_some)(h)` for a hashed one; `value.redacted_hash` is gone.
4. `node`: errors are `node.apply_error_type` (exception with one field `error: node.apply_error_kind_type`), built with
   `node.error_of(kind)` / thrown with `node.fail(kind)`; kinds `node.ae_*` (cancelled, corrupt(string), cycle(list),
   duplicate_type, failures{blocked, errors}, invalid, looping{count,node}, no_policy{node,path}, not_a_resource,
   op{action, descriptor, node, source}, output_missing{node,path}, protected, reference_cycle(list), sanitized,
   stalled(list), unknown_type, version{found,supported}). Text: `node.apply_error_text(e)`. `node.corrupt(msg)` /
   `node.invalid(msg)` throw; `node.corrupt_error(msg)` builds. Op errors: `node.op_error_type` exception with
   `error: node.op_error_kind_type` (`oe_failed/oe_partial{created,error}/oe_requires_replace/oe_unsupported`);
   `resource.op_failed/op_unsupported/op_requires_replace/op_partial(created, msg)` build the exception,
   `resource.op_error_text(e)` renders it. Ops: `node.op_type` (`op_create/op_delete/op_expand/op_import/op_refresh/
   op_release/op_update`, `node.op_text`). Policies: `node.policy_type` + `node.policy_option_type`;
   `node.schema_input(schema, pattern, policy_type)`; overrides `{path, policy: option, sensitive: bool option}`;
   schema entries `node.schema_input_type {pattern, attrs: {policy option, sensitive}}` /
   `node.schema_output_type {pattern, attrs: {ephemeral, sensitive}}` (`to_schema_input`/`to_schema_output`).
   `node.need(v, key)`, `need_string/need_bool/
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
   `typed.expand_iface` + `typed.typed_expander_type {type_id, inputs, outputs, expander}`. Typed resources with
   compile-time types: `typed.resource({...})` / `typed.records({...})` generate the record
   families, `<N>Resource` interface and `<n>_typed`/`<n>_resource_iface` wrappers (worked examples:
   `adastra_typed_test`, `adastra_custom_test`). `adastra_typed` is the compile-time generator only; the runtime it
   emits calls lives in `adastra_typed_shape`, `adastra_typed_runtime`, `adastra_typed_ref`, `adastra_typed_env` and
   `adastra_typed_convert` (all re-exported as `typed.*`). Generator functions report a compile error with
   `builtins.throw((lower gk.error)({loc, message}))` (`gk.error` returns the `list(expr_err)`), so the throw ends
   control flow at the call site and needs no unreachable return after it.
6. Observe events: `started/failed {action: node.op_type, instance: long option}`, `replace_intent {forced, reason: string option}`.
   Report: `change {after: value option, before: value option, path, sensitive}`, `create_action.replaces: long option`,
   `report.closure_type` (`closure_exact/dependencies/dependents`). Render: `render.kind_type`
   (`(lower render.kind_create)()` …), `render.who(node, descriptor, instance_option)`.
7. State: `instance {def, expansion: expansion_option_type {outputs, roots}, generation, id, inputs, outputs, partial,
   provider_state, refs}`, `instance_ref.instance: long option`, `node_state.last_inputs: value option`,
   `state {next_instance, nodes, redaction: redaction_option_type {salt}, salt: string option, types, version}`;
   `state.state_current/ns_current/ns_instance/ns_take_*` → `instance_option_type`; `state.state_node` → node_state option.
   Store: `store.store_type` (`java.object` `AdastraStateStore`, methods `load() → loaded_owned`, `lock(holder)`,
   `save(st: state_ref, revision) → revision`, `unlock()`, all throwing `store_error_type`; `file_store_new(path)`),
   `store.store_error_type {error: store_error_kind_type (conflict | corrupt(apply_error) | locked(string) | storage(string))}`,
   `store.revision_type = value.string_option_type`.
8. Engine: `engine.options_type {cancel: atomic option, checkpoint: checkpoint option, log, parallelism, protect, replace, scope: scope option}`,
   `engine.outcome_type {error: apply_error option, report, state}`, `refresh_outcome_type` likewise,
   `engine.plan_type`, `engine.error_text = node.apply_error_text`; `engine.error_of` is gone (use `node.error_of`).
   App: `app.command_type` union (`command_apply/destroy/diff/refresh({format: format option})`,
   `command_render_diff({format, plan})`, `command_unlock()`), `app.format_type`: the `themodel_java` graph's types of the
   aargvark-derived CLI model (`adastra_app_cli`), parsed by `app.command_vark` (aargvark_java `main`);
   `app.app_error_type {error: app_error_kind_type}`
   (apply | failed{count} | plan{path, source} | saved{fallback, source} | store | unsaved{attempts, source}).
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
    untyped core (`node.field_strong/weak/replace` wrapped into the shape at use).
11. Ownership (review item 5): `state.state_owned` (`destructor.local(state_type).type`), `state.state_mut`/`state_ref`
    (`lifetimes` borrows), same for `store.loaded_owned`, `engine.engine_owned/engine_mut/engine_ref`. Rust's
    `Outcome { error, report, state }` (apply/refresh take `State` by value and hand it back; `into_parts`/`store` move it
    out) maps to `into_parts()`: on an owned binding whose type is a `destructor.local` record (no destroy body),
    `x.into_parts()` consumes `x` (later uses: `use of a moved owned value`; a still-borrowed `x`: a borrow error) and
    yields a record of its fields; owned fields are fresh owned values (`move()`, borrow as `mut`/`ref`, pass on) and
    each unmoved one drops exactly once at the end of the parts binding's scope (a temporary access
    `x.into_parts().state` drops the other owned fields); plain fields read directly; an owned field that is itself a
    `destructor.local` record splits again. Splitting a `destructor.type` record (has a destroy body) is a compile error
    (Rust E0509). `x.f.move()` and `values.element_take(x.f)` stay errors: a field reached through an owned root is a
    `mut` borrow, partial moves of a root are not tracked. The Rust shape is therefore:
    `let parts = engine.into_parts(); return (({state: parts.state.move(), n: parts.count} as lower outcome_type) as
    lower outcome_own).move();` and on the consumer side `let parts = o.into_parts(); let from = parts.state.move();`
    (tests: `tests/jvm/java_owned_parts_test.att`, `java_owned_parts_fail_{moved,destructor,borrowed}.att`). An owned
    record that is not split drops its owned fields once (`destructor` `host_destroy`, declaration order; on java a
    discarded language record drops its owned parts through the target `drop` hook). The engine has the Rust shape:
    `Engine` borrows the state (`&'a mut State` → explicit `st: state_mut` on every engine function);
    `apply`/`apply_with`/`refresh`/`refresh_with` take `state: state_owned` by value and return an owned
    `engine.outcome_owned`/`refresh_outcome_owned` (`{error, report, state}`, `destructor.local`), built as
    `let outcome = (({error: ran.error, report: ran.report, state: state.move()} as lower outcome_type) as lower
    outcome_own); return outcome.move();`; `diff`/`diff_with` borrow (`st: state_ref`) and throw. `Outcome::into_parts`
    → `engine.outcome_into_parts(o)` returning an owned `{state, result}` (`result`: `engine.report_result_type`, a
    `{ok: report, err: apply_error}` union; refresh: `refresh_*`), `Outcome::store` → `engine.outcome_store(o, into)`
    (throws the error). `std::mem::take(&mut State)` → `state.state_take(st)` (moves the fields out, leaves
    `State::default()`), `*into = state` → `state.state_assign(into, state)` (`into := state.move()` on the `mut` parameter:
    the whole-value replace drops the old owned fields and moves the new value in). Consumers: `let (state, result) = apply_with(…).into_parts();` →
    `let o = (lower engine.apply_with)(g, st.move(), reg, opts); let split = (lower engine.outcome_into_parts)(o.move());
    let parts = split.into_parts();` then `parts.result` / `parts.state.move()` (examples, app); the test kit's
    `run`/`run_collect`/`refresh`/`refresh_with` are Rust's `apply(graph, take(state), reg).store(state)` helpers.
    Every engine function takes `(engine: engine_mut|engine_ref, st: state_mut|state_ref, …)`; owned locals are returned with `x.move()`; owned temporaries are bound before
    being passed (`let r = (lower t.reload)(st); f(r)`); primitive fields read out of an owned/borrowed record are
    copy-cast (`(st.next_instance as lower java.long)`), object fields are cast to their type before a host call
    (`(st.types as lower value.map_type)`); `mut` is used exactly where Rust takes `&mut` (alloc, salt, rename, merge,
    import, run), `ref` elsewhere. Host collections inside the records are not tracked by the borrow checker (documented
    gap: a `ref` holder can still mutate a map it reads). `readonly.type(T)` wraps `node.view_type`, `node.prior_type`,
    `node.valid_graph_type` (construct the `*_record_type`, then cast to the readonly type). `readonly.sealed` is not used:
    sealing is a per-binding static state and the port's build-then-freeze values (validated graph, loaded state, plan)
    cross function boundaries as values, so they are either readonly views or owned storage.
12. Coroutines (review item 6): `java.coroutine_declare({name, parameters, type})` returns `{frame_type, init, resume,
    destroy, result, new, await, type, …}` with the llvm contract (`resume → bool`, `result` read once, `await`
    loops resume/suspend). `java.coroutine_implementation({coroutine, body})` supplies the body (`java.suspend` inside
    it, `(lower c.await)(frame)` to await another frame). `java.coroutine_yield(core)` suspends the frame that owns
    `core` (`frame.core`, type `java.coroutine_core_type`) from any plain function running on that frame's thread.
    `java.suspend`, `await` and every call of a suspending function run the compile-time suspend check (no guard or
    borrow live across them). Suspension is an effect in the function type (Rust async): `java.suspending(FN_TYPE)`
    marks a function type; only coroutine bodies, functions declared with a suspending type and implementation methods
    whose object signature suspends may call suspending functions (`coroutine_yield`, `io_begin`, `run_io_of`'s
    function, resource methods declared suspending). The only boundary is the program root:
    `executor.block_on_of({type: SUSPENDING_FN_TYPE})` → plain `(fn, args…) → R throws E`, runs fn to completion on the
    current thread (use `io_direct()`) and panics on a coroutine frame thread. It is built on the java target's
    `java.coroutine_block_call({type})`, the only plain→suspending crossing (frame-thread check, then the call);
    nothing but `block_on_of` uses it. The effect cannot be stripped elsewhere: `java.cast` rejects casts that change
    suspends (suspending function values, or arrays of them, to plain function types or `java/lang/Object` and back),
    function-type conversions compare suspends, and `java.members` rejects suspending methods on host objects (host
    code calls them plainly). Recipe in `.claude/handoff-yield.md`.
    Frames are virtual threads with a semaphore handshake (`CoroutineCore`). `destroy` of a suspended frame throws an
    internal `CoroutineCancel` at the suspension point, so the compiler's unwind landings (catch-all rows that run the
    drops and rethrow) run the drops in every frame on the stack. An `await` that is cancelled destroys the awaited
    frame first. A drop that throws during destroy becomes a panic from `destroy`. `java/lang/Throwable` can be neither
    declared nor caught (compile error), because catching it would swallow the cancel. Catch the declared exception
    type instead. Panics (`java.panic`, JVM Errors/RuntimeExceptions) propagate through `resume`/`run_next`.
    `executor_java` runs sets of frames: `executor.set_of({coroutine: CO})` → `{set_type, set_new, slot_of, spawn,
    count, run_next, destroy_all}` (`slot_of` before `init`, `spawn` after; `run_next` blocks on a wake queue and
    rethrows CO's exception typed after removing the frame). IO: `executor.io_type` is `framed(slot) | direct`.
    `executor.run_io_of({type: FN_TYPE})` → `(io, fn, args…) → R throws E` runs `fn` on its own virtual thread
    (`java.offload_start`) while the frame yields through `coroutine_yield`; FN_TYPE must be plain, the built function suspends. Its `on_done` and `run_next` follow the
    `slot.phase` wake protocol, so the frame is queued once, after the IO has finished (`direct` = call inline,
    used outside an executor). `executor.catch_unwind_of({type: FN_TYPE})` → `(fn, args…) → {ok, panicked}` turns
    panics into a value and leaves `E` and the cancel to propagate (it suspends iff FN_TYPE suspends; a suspending fn
    runs through `java.unwind_run_suspending` over a `java.unwind_body_suspending_type` task, never a Runnable). `java.implementation_*` accept
    `java.host_interface` objects (`Runnable` tasks and wakers). The engine's jobs are coroutines on that executor
    (`adastra_job`, body = `run_job` inline, so synchronous ops complete in launch order exactly like
    `FuturesUnordered` on one task). `resource.context_type.io` carries the job's `io` (port-internal field) or, on
    the engine's own paths (`fetch_live`, `act_expander`), the caller's `io` that `apply`/`diff`/`refresh` received
    (stored as `engine.io`). The test kit's gated/latency waits and every exterra provider
    call (`io_provider_of` in `adastra_exterra`) go through `run_io_of`. The completion-service executor and the
    `jdk.virtualThreadScheduler.parallelism` property are gone. The call-site recipes are in
    `.claude/handoff-jvm.md` (compiler worktree).
13. Suspends mirrors Rust `async` exactly: a function (or interface method) is `java.suspending` iff its Rust
    counterpart is `async`. Suspending: `resource.resource_type` create/delete/fetch/import_/plan/refresh/update
    (schema plain), `resource.expander_type.expand`, `typed.resource_iface` + `typed.expand_iface` methods and the
    generated `<Name>Resource` methods (`gen_kit.suspending_type`), `store.store_type` load/lock/save/unlock,
    `resource.default_*`/`unless_dry` (and its `f`), the engine's resolve/prior/fetch/plan/launch/run paths and
    `apply`/`diff`/`refresh` (+ `_with`), `fixup.import_`/`import_with`, exterra `host_provider`/`host_describe`/
    `host_list`/`register_generated` (and the generated `register`), `adopt`, the `io_*` provider wrappers, app
    `run`/`run_command`, the test kit's run/diff/refresh helpers and mock ops. Rust's ambient runtime is the explicit
    `io` parameter: every suspending entry point that needs IO takes `io: executor.io_type` first. The blocking
    provider/session/client code runs through `run_io_of` (plain functions on their own thread; their Rust futures
    are the leaves `run_io_of` awaits). `executor.block_on_of` appears only at program roots (Rust `block_on` /
    `#[tokio::main]` / `#[tokio::test]`), always with `io_direct()`: app `main_code`, the app's saver thread, the
    example mains, the describe and migrate helper mains, a custom bundle's `entry` (a separately loaded program), the
    test kit's `t.run_test` (and `ex.run_test`, plus a local `block_test` in tests whose bodies throw a checked error:
    `schema.error_type` in the exterra errors/provider/host tests, `node.apply_error_type` in the custom and state tests),
    and test threads standing in for `tokio::spawn`. Nothing else crosses: no `java.cast` between suspending and plain
    function types (compile error), and `java.coroutine_block_call` is used only by `block_on_of`. Plain Rust functions (`inline_fn`, `schema`, sync `#[test]`s)
    stay plain.

14. Pipe chains (review 2026-12-28): a call whose first argument is itself a call is written as a pipe,
    `(f a) | g b` = `g(f(a), b)`: sexpr `(pipe (call f a) g (tuple [b]))` instead of
    `(call g (tuple [(call f a) b]))`, left-nested for longer chains (the examples and their tests). The pipe's argument
    is spliced when it is a record or tuple value, so a single java-record argument stays wrapped: `x | f (graph,)`
    (`(tuple [graph])`). `x | f ()` passes a 1-tuple, which a single-parameter java function does not accept, so
    one-argument wrappers (`*_field`, `option_*_of`) stay plain calls.
15. Shared code lives in its project, not in `code/adastra`: json on the java target `code/json/json_java.atz`, const
    JSON values `code/json/json_dynamic_value.atz`, `code/jvm/java_console.atz` (program builders) and
    `code/jvm/java_system.atz` (host `System` calls), `code/protobuf`, `code/tfplugin`. Host declarations used by more
    than one module go there instead of being copied (`merman-tool dups --budget`).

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
- Ctrl-C in `adastra_app` (`run_interruptible`/`interrupt_run`): one shutdown hook per locked run, never removed.
  `java.function_declare` has no description slot, so the design lives here. The hook returns at once when the run's
  `CountDownLatch` is already at 0 (normal exit: nothing printed); otherwise it marks `interrupted`, prints
  "interrupted; finishing the operations in progress, then saving the state", sets `cancel` and awaits the latch. The
  latch is counted down only after the final save and the unlock, so the JVM's shutdown waits for both (the hook owns
  finish + save + unlock). `main` never calls `System.exit` while the hook can be running: it computes an exit code,
  then `Runtime.halt(code)` when `interrupted` is set (shutdown already in progress — `exit` would block forever and
  the default SIGINT status would be 130 instead of Rust's result-derived code) and `System.exit(code)` for a
  non-zero code otherwise. `adastra_app_test` covers it by sending SIGINT to a child process running the app. Owned
  values may be tagged-variant payloads (`AdastraSaverItem.snapshot: state_owned`);
  the payload is borrowed out of the union with `match`, never moved out.
