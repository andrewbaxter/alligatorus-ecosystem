# tracker handover (eco worktree .work/eco-tracker, branch `tracker` off `http` 22fb4b75)

Wrapper `.work/bin/at-tracker` (compiler-int = compiler `http` e0f46a2e, schema 118, cache .work/cache-tracker).
Regenerate: `python3 -m builders [files]`; check: `python3 -m builders --check`; tests: `at-tracker test
tests/<group>/<name>.att --jobs 2` (one batch at a time). Lint: black -l 120 + ruff (paths in the task brief).
Never read lifetimes.py/borrows.py/destructor.py whole: grep, then `sed -n` ranges <= 80 lines.

## 1. What the tracker is today (surveyed 2026-11-22, all in builders/memory)

One global table object, the `lset` (lifetimes.py `_lset`/`_lset_borrows`, ~lines 436-1680), keyed by GENERATION:
`live["gen:level"]` (level live counts), `borrows["gen/root"]` (live reservation ids of a root), `bkinds`/`bpaths`
["root/id"], `blocs`/`bhows`/`bstakes`/`bgens`[id], `broots`[gen], `dropped["gen:binding"]`, `gens`, `scope_gens`
[scope id], `merges`[branch gens], `ids`, `activations`. Generations are keyed by compiler scope id (`tm.scope_id` =
`eval.scope_id`, `fork(long scope)` → `fork_gen{src, scope}`, `merge_gen{gens, id, scope}`, `merge_pick`). The
compiler will REVERT `eval.scope_id` and the `fork` scope argument after this rework.

Provenance is carried by TYPES, not runtime values: an `lborrow` type object (borrows.py `lb()`, fields `kind, under,
owned, declared, origin, path, held, level, loans, payload`) is made per load/cast/access. `origin_t = {root: int,
gen: int, level: opt int, via: [int]}`, `held: opt int` (a reservation id), `loan_t = {root: int, path, kind, id,
via}`. Every origin stems from a binding USE (where the compiler hands a `BindingSetter`): `lbb.use`, `lpb.use`,
`lbinding.use` (→ `luref{setter}`), `obinding.use` (→ `oref{setter}`), tagged.py `_ub_origin`; fields/elements/
methods/match/casts/landings copy the parent origin (h_wrap, lunion, lmeth, braw, reborrow, upcast, `_merge`);
parameters are fresh roots with nothing registered; call results carry loans built from the arguments' origins.

Root bindings (tracker roots, each with an int id from `tracker.next_id`): `lbb` (borrow binding), `lpb` (payload
borrow binding), lifetimes `lbinding` (owner; `tid`/`tgen`), destructor `obinding`, collections/tagged.py `ubinding`.
Level holders: `lbinding.level` (taken at the `luref` cast to `L<i>`), `latb` (an `L<i>` binding: level at bind),
`obinding.lvl` (`leveled` types: level at bind; a level taken through an `oref` cast also holds a shared borrow).
The compiler merges ONLY branches that fall through (`controlEnded` branches are excluded; exits run
`drop_scope(fork=true)` on forks of the bindings), and `merge` of a binding sees only forks of itself.

## 2. Design (owner's decision applied)

### 2.1 Borrow tracker: per-root state, resolve-at-use

- `rref_t = {id: int, setter: eval.binding_setter}`: a root reference. `origin_t = {root: rref_t, level, via}`
  (no gen). `loan_t = {root: rref_t, path, kind, id, via}` (public `loans_m`'s loan shape changes accordingly: the
  design requires it; destructor.py's `loan_t` is lifetimes' via `loan_t(e, module=True)`).
- `stake_t = {id, kind, path, loc, how}`; `rstate_t = {stakes: list(stake_t)}` is a root binding's OWN tracker
  state (a mutable record held by the binding object). Every root binding object (`lbb`, `lpb`, `lbinding`,
  `obinding`, `ubinding`) holds an `rstate` in place of `gen`/`tgen`, and implements the in-language interface
  `root_m` (`tracked(()) -> rstate_t`), defined next to `lset` so the tracker methods can call it.
- Resolution: `tracker.resolve(rref) -> option(rstate_t)` = `setter.get({xx, loc})`, reinterpreted to `root_m`
  (a root's setter leads to the root itself: wrappers' part setters unwrap, `setter_get_inner`), `.tracked()`. None
  = the root is out of scope / being dropped itself: a CHECK (borrow, use_check, borrow_as, derive-with-check,
  activation) on an unresolvable root is a captured error ("borrow: the root of this reference is no longer in
  scope"); a RELEASE (unborrow, unreserve) on one is a no-op (the stake left with the root).
- One id, one root: a reservation id stakes exactly one root (its value's `origin.root`); loans stake their own
  root each. LANDINGS: `_merge` (the landing type) takes origin/path from the first rooted arrival as today and
  holds a fresh id `F`; every OTHER rooted arrival's root becomes a LOAN of the landing type (one per distinct
  root, fresh id, path = that arrival's, kind = the landing's kind), and the arrivals' loans are unioned (same
  id kept once). `land()` in arrival k's own context registers (checked against k's fork) only what k itself
  roots: `F` on the landing origin's root if k's root is it (at k's path), else the loan for k's root; ends k's
  own held/loans. The scope merge unions the roots' states (2.3), so `F`/the loans are live after the join
  wherever an arm registered them. `adopt`'s "copy to every generation" and `bstakes`/`bgens` disappear.
- Tracker methods stay on the `lset` object (`tracker`, the module's one set), taking `root: rref_t` (+ `xx`)
  instead of `gen`+`root: int`: `borrow`, `use_check`, `reserve`, `derive` (narrows the from-stake's path; now
  on one root), `borrow_as`, `activate`/`deactivate`/`activation_check` (unchanged: call-duration, not branch
  state), `adopt` (one root + loans as above), `unborrow{root, id}` (= `unreserve`: one stake ends; the
  `unreserve`-everywhere pattern is gone), `root_drop{state, id, what}` (the dropping binding passes its own
  state: no resolution during its own drop). Deleted: `cur_gen`, `copy_gen`, `fork_gen`, `merge_gen`,
  `merge_pick`, `unborrow_all`, every generation table, `tm.scope_id`, `merge_gen` helper (borrows.py 1918).
- `fork`: the binding copies its `rstate` (new list, same immutable stake records). `fork_inner` keeps
  forwarding the compiler's `fork` argument to the inner (the interface is the compiler's; it becomes `()` with
  the revert) but nothing reads it.
- Temporaries: an unbound value's drop releases through the root's setter in the drop context. Needs the
  `dropctx` compiler (drops see the live scope, a binding not resolvable during its own drop): under the OLD
  `Eval.dropContext` nothing resolves, so temporaries' reservations never end → false "still borrowed" errors at
  root drops and false conflicts. Those are the expected drop-path failures until compiler-int is rebuilt.

### 2.2 Merge rule for root states
`merge` of a root binding unions the branches' stakes by id; an id present in several branches with different
path/kind merges to the common path prefix (`h_common`) and `mut` if any branch has `mut` (today's `adopt`
rule, moved into the structural merge; a landing's arrivals narrow their stakes differently). A stake live in one
branch and ended in another stays live after the join (conservative: the value may still be held on the
continuing path; it ends when its holder ends). Moved-on-one-path stays destructor's "owned value moved in some
branches but not others" error; loans differing per branch stay destructor's loans error.

### 2.3 Levels (L<i>, lifetimes sets)
A level set is a module-level value used from many bodies (tests bind `lifetimes.set` at module level), so its
per-body liveness cannot live in a binding of the set. Per-binding state is the binding's own level (`lbinding.
level`, `latb.lat.level`, `obinding.lvl`), nothing else: `live`/`dropped`/`acquire` go. The check at an owner's
release (drop/move/reassign at level i) is "is any LIVE binding of this set with level > i in scope"; that is
the compiler's live scope, which no in-language code can enumerate, and a binding has no handle (setter) at bind
time (`ScopeEntrySetter` is made at lookup, ConstEval 141/279), so the set cannot keep a roster of setters.
FINAL design (needs a compiler affordance, coordinator's call; recommended): `eval.scope_bindings(xx) ->
list(eval.binding)`, the current scope chain's entries' bindings (a speculative drop scope included); release
scans them, `reinterpret_opt` to `root_m` (gains `levels(()) -> list({set, level})`) and errors on a higher
level of the same set. No table, no key, exact liveness. Alternative: `bind`/`initial_bind` receive the entry's
setter and the set keeps per-body rosters of setters (needs `eval.scope_body` keys and pruning). Known gap for
both: a level holder hidden inside a generic wrapper binding (readonly's `_plain_binding`/`_sealed`, composite
parts) is not seen; today's global table sees it.
INTERIM (this pass, DELETE when the affordance lands): the set keeps `live: map(body unique -> list({id, level}))`
keyed by `eval.scope_body(xx)`: acquire pushes, the holder's release removes its id, an owner's release scans
its body's list. Not branch-aware: a holder dropped in a speculative (exiting) branch is removed for the
continuing path too → MISSED errors after an early exit; never a false error (bindings drop LIFO; moved holders
are the destructor's error). No scope ids anywhere.

### 2.4 Public surfaces
lifetimes.atz / destructor.atz exports and the `-sys` keys unchanged in name; `loans_m.loans` element shape
changes (root is an `rref_t`). `lifetimes.set` keeps `{name, count}`.

## 3. Status
- 2026-11-22: survey + design written (this file). Implementation not started.

## 4. Next
1. lifetimes.py: `root_m`, `rref_t`/`stake_t`/`rstate_t`, rewrite `_lset_borrows` over resolved states, delete
   generation methods/tables, interim `live` by body; `_lbinding`/`latb`/`luref`/`lat` without gens.
2. borrows.py: `origin_t`/`loan_t`/`origin_of`, `lbb`/`lpb`/`lbs`/`lps` with `rstate`, `_merge`+`land`, all
   `cur_gen` sites, drop paths; delete `merge_gen`, `loans_unreserve` (→ plain releases).
3. destructor.py: `obinding`/`osetter`/`oref` rstate, `lvl_rec_t` without gen, `_lvl_*`, oref cast/reassign/move.
4. tagged.py `ubinding`; target_mb.py delete `scope_id`.
5. Regenerate, --check, lint, tests memory/collections, then llvm/core/javascript/json*/matrix.
