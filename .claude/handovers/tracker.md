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

### 2.1b Reborrow provenance (owner's decision 2026-11-22, implemented in borrows.py `_lbb_impl` `use`)
A reference loaded or derived through a borrow binding (`lbb`) that HAS an origin is rooted at that origin: the
reborrow inherits the borrowed place's provenance (root, the place's path, the origin's `via` plus the binding's own
id), as Rust's `&mut t.data` through `t: &mut T` lives as long as the borrow of the place, not the local `t`. The
binding is a HOLDER of its own stake on that root (registered "bound" at bind, ended by its drop), never a root: its
own `rstate` stays empty, so what derives from it (field access, `lmeth`, element access, `h_wrap`: all derive from
the loaded reference's origin) can outlive it (a labeled block's landing, a lifetime function's output) and is
checked against the ORIGIN's root (alive, or refused there: an owner dropped while borrowed). Only an lbb WITHOUT an
origin (a borrow parameter, `initial_bind`: the callee cannot see past it) is itself a root: loading it yields the
reference rooted at it (level: its declared one, else none), so its derived borrows refuse to leave the function
(`leaves_i`) and are refused at a landing the binding does not survive. A `use` of the binding while a reborrow is
live is a conflicting use of the place (the reborrow's stake is not excepted: Rust's rule). The alias (`payload`)
case is now just "read in place, not materialized" on top of this rule. Tests: escape-test (block + lifetime
function reborrows assigned through), escape-test-err-ret-through-owned/-block-through-owned (owner dies),
escape-test-err-ret-through-param (parameter root).

### 2.2 Merge rule for root states
`merge` of a root binding unions the branches' stakes by id; an id present in several branches with different
path/kind merges to the common path prefix (`h_common`) and `mut` if any branch has `mut` (today's `adopt`
rule, moved into the structural merge; a landing's arrivals narrow their stakes differently). A stake live in one
branch and ended in another stays live after the join (conservative: the value may still be held on the
continuing path; it ends when its holder ends). Moved-on-one-path stays destructor's "owned value moved in some
branches but not others" error; loans differing per branch stay destructor's loans error.
Loans a binding holds (`obinding.owned`'s `loans_m`, `lbb.lloans`) merge to the UNION BY ID (`borrows.loans_add`,
the landing merge's rule): the branches' values hold the same loans (root/path/kind, ids aside, checked) but each
branch registered its own ids as stakes, and the state union keeps a stake released in one branch and live in
another, so the merged binding must end every id when it ends (2026-11-22: loans-test step `branch1`, `set r =
pend(x)` in one branch, gave a false "dropped while borrowed (bound)" at x's drop because the merged `r` kept one
branch's loans). `obinding.merge` retypes `owned` by `with_loans(union)`.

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

## 2.5 Implementation plan (worked out 2026-11-22, not yet coded; line numbers = commit f9f69588)

Shared helpers (lifetimes.py, replacing `_live_t/_ints_t/_bkey/_lkey/_merge_t/_merge_key/_rkey`, lines 179-255, 432):
- `rref_t(e) = rec{id: int, setter: setter_t}`; `stake_t(e, module) = rec{id, kind: bkind_t (lowered in bodies, as
  loan_t does), path: path_t, loc: types_loc, how: str}`; `rstate_t(e, module) = rec{stakes: list(stake_t)}`.
- `root_m` interface (def_iface in module `x` next to `lset`, exported to `x2` like `lat_m`: `x2.append(e.let(n,
  e.rec(p("type", e.fld(e.v("k1"), n)))))`): `tracked(()) -> rstate_t`. Implemented by lbb, lpb, lbinding, obinding,
  ubinding as `e.impl_interface(e.v(obj), t(e, "root_m"), p("tracked", in_(e, "st")))`.
- Resolution inside lset methods: `e.match_of(tm.setter_get(e, a(e,"root","setter")), "__g", None, p("none", ...),
  p("some", im0(e, "root_m", "tracked", reinterpret(e, e.v("__g"), "root_m"))))` (must_reinterpret is a JVM
  checkcast, ReinterpretArgs.java: an interface target should work; VERIFY with the first test run, it is the one
  unproven step). Methods take `xx: e.types_expr_context()`, `loc: e.types_loc()` (borrows.py `xl()` 1509).
- lset fields: id, name, count, ids, activations, live (interim: `list(rec{body: unique_t, holders: list(rec{id,
  level})})`, body = `e.call(e.eval_builtin("scope_body"), xx)`, uniques compare with `e.eq` as `same_set` does).
- lset methods: `next_id`, `state_new(()) -> rstate_t`, `state_copy(rstate_t)`, `state_merge({self, others:
  list(rstate_t)})` (union by id; same id: `h_common` paths, mut if any), `borrow{xx,loc,root:rref_t,path,kind,id,via}
  -> eresult(int)` (unresolvable root = captured error "borrow: the root of this reference is no longer in scope"),
  `use_check{xx,loc,root,path,kind,except: opt int,via,what}`, `reserve{xx,loc,root,path,kind,id} -> int` (an
  unresolvable root, e.g. a use through `binding_setter_consumed` in a default drop path, registers nothing: the
  root is ending), `derive{xx,loc,root,from: opt int,id,path,kind,ext,how} -> int`, `borrow_as{xx,loc,root,from,to,
  path,kind,via,how} -> eresult(int)` (from's stake path kept, `kind` the new one, excepts [to, from]),
  `unborrow{xx,loc,root,id} -> int` (no-op on none), `unstake{state, id} -> int` (a binding ending a stake on
  ITSELF during its own drop/move: destructor `_lvl_release`'s held borrow), `root_drop{loc, state, id, what}`
  (the dropping binding passes its own state), `activate/deactivate/activation_check` unchanged (root: int id),
  interim `acquire{xx, level, id} -> int` and `release{xx, loc, level, id, check} -> eresult(int)` (remove own id
  from the body's holders, then if `check` error for any holder with level > arg.level: message as today
  "lifetime <name>: an owner of level i is dropped while a value of level j is still alive").
- Deleted: `adopt`, `unreserve`, `unborrow_all`, `cur_gen`, `copy_gen`, `fork_gen`, `merge_gen`, `merge_pick`,
  `_lset` `live/borrows/bkinds/bpaths/blocs/bhows/bstakes/broots/bgens/dropped/gens/scope_gens/merges` fields
  (c_set 1640-1678), conflict_check's "use in gen"/"registered in gen"/"dropped in gen" notes (552-585).

borrows.py sites:
- `origin_t` 557-563 → `{root: rref_t, level, via}`; `origin_of(e, root_rref, level=None, via=None)` 571; add
  `rref(e, id, setter)`; `origin_root` 597 returns the rref (callers needing the int: `.id`: `activate` 4014,
  error texts). `loan_t` 505 root → rref_t; `_loan_spec_t` 516 too. Callers of `origin_of`: 666 (`level_view(e,
  under, owned, root_rref)`), 3552/3555 (`lbb.use`: `rref(in_("id"), a(e,"setter"))`), destructor 1842/1931/2028/
  2232/2254 (`rref(in_("id"), in_("setter"))`), tagged 215 (`_ub_origin(e, ub)` → needs the uref's `in_(e,
  "setter")`: callers 220 (`_ub_use`), 949 both run inside uref methods with `in_("setter")`; change the signature).
- `_reserve` 451 / `load_held` 466 / `cast_held` 474: drop `gen`, root is an rref. `_unreserve(e, origin, held)`
  614 → `unborrow{root: origin_root(origin), id}`; callers 1234, 1665, 1672, 1911, 2008 (`release()`), 2983
  (`arg_release`: `in_("origin")`), 4054 (`lmeth` rh). `loans_unreserve` 524 and `loans_end` 536 → ONE
  `loans_release(e, loans)` = unborrow per loan (callers 548-area, 3402 drop, 4059, destructor 1666 `_loans_release`
  804-816). `reservation_end` 672 passes the type's origin.
- `promote_m` 624: `borrow_as` with `root: origin_root(origin)`, no gen. `h_use` 1550-1596: `use_check` with the
  rref. `hold()` 1630-1676 and `derived_held` 2043-2074: `derive` with the rref, no gen. `merge_gen` helper
  1918-1938: delete (import in lifetimes.py 77, destructor 172, tagged 31).
- `_merge` 2371-2455: keep `__jt`/`__jk`/F; build `loans` = union by id of all arrivals' loans + one loan per
  distinct root id of rooted arrivals other than `__jt`'s root `{root, path: that arrival's path, kind: __jk, id:
  next_id, via}` (two arrivals on one such root: one loan, `h_common` path). `land()` 2173-2245: if `same_held` skip;
  if dest_holds/dest_lends and this arrival has an origin: `to` = dest.held when `origin_root(..).id ==
  origin_root(dest origin).id`, else the dest loan whose `root.id` matches (`kind` the loan's); `borrow_as{root,
  from: held, to, path, kind, via, how: "landing"}`; then `release()` (held only; the loans are the landing's now,
  NOT ended; `release_all` there goes). `carrier()`/`adopt` go.
- `lborrow.bind` 3286-3345: `borrow_as` without gen; the binding stores `lloans: list(loan_t)` (was `lids`) so its
  drop can `unborrow{root: loan.root, id}` per loan. `initial_bind` 3366-3380: `lbb(r, tr.state_new(()), next_id)`.
  `lbb` objects 4234-4256: `gen` → `st: rstate_t`; `lbb` helpers 3202/3459; `lbs.set` 3651-3674 must read `st` from
  the CURRENT binding (`setter_set_inner(..., lambda cur: ...)`, as `lsetter.set` does) not the captured one.
  `lbb.drop` 3563-3600: `root_drop{state: in_("st"), id}`, `unborrow{root: origin_root(lb origin), id: in_("id")}`
  when it has an origin, loans released. `fork` 3603-3615: `state_copy`. `merge` 3617-3645: `state_merge`.
- `lpb` 3677-3812 same pattern (`ids` registered on `elem origin root`: `unborrow{root: origin_root(elem origin),
  id}`); `payload_borrow_bind` 3839-3911 `fresh()` without gen. `call_of` 4625-4660: `borrow` per loan without gen.
- `tm.scope_id` (target_mb.py 715-718): delete; `fork_inner` 721-724 stays (forwards the compiler's fork arg).

lifetimes.py sites: `_lbinding(e, inner, lown, level, id_, set_, st, tid)` 256; `_latb(e, inner, lat, id_, set_,
declared)` 272; `_acquire(e, set_, level, id_)` 324; `_release_er(e, set_, level, id_, check)` 328; `_lown` bind
1770-1788 (`tr.state_new`, ids); `_lbinding_impl` 1815-2027 (use: `lsetter`/`luref` carry `st`, `tid`; drop:
release + `root_drop_er(st, tid)`; fork: `state_copy`; merge: `state_merge`); `luref_m`/`luref` fields 2056-2066
+ objects 2986-3082 (`gen`/`tgen` → `st`); luref cast 2085-2170 (`_acquire(set, lvl, in_("id"))`, `level_view(...,
rref(in_("tid"), in_("setter")))`); luref.set 2244 (`__cur.st`, `__cur.tid`); `lat` bind pre 2590-2594 (`lid =
set.next_id`, `acquire{level, id: lid}`, binding uses `lid`); `latb.drop/fork/merge` 2729-2855 (no gens);
`latsetter` 2857-2879. Module 3094-3119 lset def, 3166 tracker creation, exports 3205-3226 (+ `root_m`).

destructor.py sites: `_obinding(e, inner, owned, moved, st, id_, lvl)` 749; `_obinding_new` 762 (`tr.state_new`);
`_loans_release(e, owned)` 804 (unborrow per loan); `lvl_rec_t` 3239 → `{set, level, id, held: list(int)}` (helds
UNION at merge: a level taken separately in two branches has two borrow ids; both end at release); `_lvl_rec/_lvl_one`
934-944; `_level_new` 951-1011 (`__li = ls.next_id`; `acquire{xx, level, id: __li}`); `_lvl_release(e, lvl, st,
fail)` 1014-1054 (`unstake{state: st, id}` per held; `release{level, id, check: true}`); `_lvl_fork` 1057 → the
list as is (records immutable, replaced wholesale); `_lvl_merge` 1103-1166 (no gens, no merge_pick; helds unioned);
`_obinding_impl` 1191-1410 (use: `osetter`/`oref` carry `st`; drop: `_loans_release`, `_lvl_release(lvl, st)`,
`root_drop_er(st, id)`; fork: `state_copy`; merge: `state_merge`, owned = this branch's (the loans check already
requires equality)); `osetter.set` 1392-1408 reads `st` from `cur`; oref cast 2036-2125 (`tr.borrow{root: rref(id,
setter)}`, `acquire{level, id}`); oref.set 2300-2350 (`__cur.st`); `_moving` 2436-2462: resolve `__cur` through
`field("setter")` (as oref.set does) for `st`; objects 3265-3333 (`gen_id` → `st`). `owned` temp drop 1651-1688:
`loans_release`.

tagged.py: `ubinding` 398-417 (`gen` → `st`), `_ub_new`/`_ub_with` 186-210, `_ub_origin(e, ub, setter)` 213, bound
366 (`tr.state_new`), drop 568 (`root_drop_m(in_("st"), id)`), fork 574-583 (`state_copy`), merge 615 (`state_merge`).

## 3. Status
- 2026-11-22 (agent 7, CLOSING): the design of §2 is landed and green. Branch `tracker` head 3f52ff86 (compiler `http`
  395a355b, schema 123). FULL SUITE `at-tracker test --jobs 2 tests`: 1546 tests, 0 failed, 643 s (was 1546/55 at
  agent 6). Whole-tree regen: no module differs; `--check` exit 0; black/ruff clean. GROUPS: collections 79/0, core 9/0,
  css 10/0, editor 10/0 (under `--jobs 2`, no solo rerun needed), http 4/0, javascript 16/0, jiff 353/0, json-echo 49/0,
  json-echo-dynamic 1/0, json-js 1/0, json-two 8/0, llvm 18/0, matrix 607/0, memory 129/0, merman 2/0, model 72/0,
  net 1/0, numeric 8/0, ormning 77/0, platform 17/0, postgres 1/0, sqlite 6/0, synth 1/0, uv 9/0, wasm32 46/0, web 12/0.
  What each pass fixed (all eco-side; the two classes agents 5/6 reported as "compiler-side" were not):
  (1) 5fb27b7c target_mb.py `fn_call_impl`: a tuple ARGUMENT BUILT IN HOST CODE and handed to a dep call by host code
  (siphash `tup(graft(hashed), key(0), key(1))`) had its own code (the compiler hoists literal parts' code into the
  literal, parts arrive code-free) never emitted: `cve_code(argv)` is now emitted before the converted parts' codes
  (not when the single element IS argv). Fixed the "use of undefined value %tN" class: core values(-ir), collections
  hashmap/idmap-llvm/owned(-ir), llvm i128, wasm32 4, model themodel-llvm, merman stylus-recorder, editor layers/state/ui.
  (2) d01d06ea jiff core.py `Ctx.param_lets`/`rebound` + kit.py `rt_<inner>` op: borrowed (`ref_`) and sink parameters
  are read through a local bound at the body start (as owned ones were). Root cause of the 36 jiff-llvm-test-* failures
  (stake-history diagnostic, now5.log): a host-held grafted parameter reference (`op_w` from the ops record) used in
  several match arms was released only on the paths that consumed it; an arm leaving by `c.fail` (return_to without
  using `w`) kept the reservation in its arrival fork, the `fn` landing's union kept it (2.2's rule, correct) → live at
  the parameter's drop. Through a local lbb the stake ends on every exit path (drop_scope); each use is a fresh load.
  The root-level errors of jiff-llvm-test-now were a cascade (`h_funcdep_call` fails on the callee body's cell errors).
  (3) c6830528 webgl_uniforms.py `ut_vec` set and 3f52ff86 glsl.py (`h_construct`, the multi-parameter function call
  split, the builtin overload call): the same tuple-code shape on the GLSL/uniform side, which agent 6's audit had
  wrongly cleared ("code-free or constant arguments"): `(mix(..), mix(..), 0, 1) as vec4` lost the mix definitions
  ("'t5' : undeclared identifier"), so the editor canvas program never linked, `getUniformLocation` returned null and
  `cv_new` trapped at startup (editor-canvas-test "until timed out: host.idle()", calligraphy); web-wiggle's fragment
  shader lost `t37` (drawArrays INVALID_OPERATION, black canvas). Found by instrumenting WebGL2RenderingContext in the
  kept test dir (compileShader/linkProgram logs), not an environment issue. The tuple's own code is emitted first at
  every site that splits a tuple whose parts may carry hoisted code; `h_fields` (constant (key, type) pairs) unchanged.
  Nothing tracker-attributable is open; no compiler change was needed beyond 395a355b.
- 2026-11-22 (agent 6): REBORROW PROVENANCE landed (9a7f2971, rule in 2.1b; compiler 395a355b, schema 123): `lbb.use`
  roots a load at the binding's ORIGIN when it has one (path = the borrowed place's, via + the binding's id); only an
  origin-less lbb (parameter) is a root. Fixes editor raster-test (`rt_data`: `return t.data as mut` through the local
  `tiles`) and http-test. http root 684 identified with the root-keyed stake diagnostic (puts "reserved"/"reached" at
  http-proto's `value` load / `value.len` / `value.at(..)`; the failing check: `use_check` "borrow cast" at path
  `value.\`): the `value` lbb of http-proto `header_name_write` (proto.py ~383, bound by inarybay_llvm_nodes `node_fn`
  from the gen_args record part, an origin: the generator's state slot), whose body yields `(value.at(0), __rest.move())`:
  the element reference derived through `value` left the body, and `node_fn`'s `scope_with` dropped `value` → the
  landing's check on root 684 found it out of scope. Same shape as raster; no compiler cause. Three new escape tests
  (block + lifetime-function reborrow pass; owner-through-lbb and parameter-lbb escapes refused for the right reasons,
  verified by `at-tracker build`). Whole-tree regen: no module differs; `--check` exit 0; black/ruff clean.
  GROUPS: editor 10/5 FAILED — all five (canvas, layers, state, ui, calligraphy) are ONE COMPILER llvm codegen bug,
  NOT tracker: `opt: use of undefined value '%tN'` as the first operand (`m`, the hashed int/pointer) of
  `call i32 @siphash13_u64.uniq_..(i64 %tN, i64 .., i64 ..)` (the hash aspect's SipHash call, llvm_ir.py `c_sip_dep`);
  reproduced with the PRE-change lifetimes-sys (commit a8e59382's) in a scratch tree → independent of this branch.
  http 4/0. jiff 353/36 FAILED — all `jiff-llvm-test-*`, one class: a "reserved" stake (a call argument's reservation,
  e.g. the `tz` load for `return temporal_offset_conflict_resolve_with(conflict, dt, o, tz, sub)` in
  fmt_temporal_parse.py `temporal_to_ambiguous_zoned`, compiled by core.py `call`/`ret` to
  `return_to(fn, ok(match f(.., tz, ..) {ok => value, err => return_to(fn, err)}))` inside nested match arms that all
  return) is PUT once at the argument hoist and UNBORROWED only in forks (stake-history diagnostic on tz-6: id 221 put
  at lifetimes-sys 33484, "unborrow resolved" at 33133 and 33243 — two arms of the call's result construct — and once
  more at the body's 109188), yet the root (`tz`, a borrow parameter lbb) is dropped at 109188 with the stake still in
  its state: the continuing/adopted state never sees the arms' releases (= 2026-11-22 agent 5's shape (A), which
  395a355b did not cover for this nesting). Also `jiff-llvm-test-now`: `now.system_report(out as bytes_mut)` then
  `c.write(out, out.len)` — the argument's "borrow to under" reservation (id 2 on the OWNER root `out`) is still live at
  `out.len` and at `out`'s drop: the same class on a call in plain sequence; IDENTICAL errors with the pre-change
  lifetimes-sys (old-tree build) → pre-existing, not the reborrow rule. Repro: `at-tracker build
  code/jiff/jiff-llvm-test-tz-6.atz` (~5 min) / `code/jiff/jiff-llvm-test-now.atz`. Diagnostics all reverted.
  ALL GROUPS (`at-tracker test --jobs 2 tests/<group>`): tz6: 1 tests, 1 failed, 335.8s; editor: 10 tests, 5 failed, 204.1s; http: 4 tests, 0 failed, 476.1s; jiff: 353 tests, 36 failed, 1522.3s; memory: 129 tests, 0 failed, 48.1s; collections: 79 tests, 4 failed, 53.7s; llvm: 18 tests, 1 failed, 10.9s; core: 9 tests, 2 failed, 4.2s; javascript: 16 tests, 0 failed, 4.3s; json-echo: 49 tests, 0 failed, 11.0s; json-echo-dynamic: 1 tests, 0 failed, 2.0s; json-js: 1 tests, 0 failed, 2.7s; json-two: 8 tests, 0 failed, 10.6s; matrix: 607 tests, 0 failed, 191.9s; uv: 9 tests, 0 failed, 40.0s; model: 72 tests, 1 failed, 197.5s. The collections (hashmap, idmap-llvm, owned, owned-ir),
  llvm (i128), core (values, values-ir) and model (themodel-llvm) failures are the SAME compiler llvm codegen class as
  editor's ("use of undefined value '%tN'": a register used before its definition, the siphash call's first operand /
  `load i64, ptr %t8`); core and model compiled NO memory module. Everything else green. Tracker-attributable
  failures: none.
  FULL SUITE (`at-tracker test --jobs 2 tests`, 9a7f2971 + this note): 1546 tests, 55 failed, 568s: 36 jiff-llvm (the
  stale call-argument reservation class above) + 19 of the compiler llvm codegen class (editor 5, collections 4, wasm32
  4: hashmap/idmap/owned/values, core 2, llvm 1, model 1, merman stylus-recorder 1, web web-wiggle 1: `store float
  %t244` undefined). Both classes need the compiler owner; nothing left on the eco side for them.
- 2026-11-22 (agent 5, later): compiler 395a355b fixed (A)+(B). raster-test/http-test now fail with "the root of this
  reference is no longer in scope" (an unresolvable root at a landing/catch arrival; raster = a borrow derived from the
  local lbb `tiles` returned out of the block: design question lbb-rooted escapes; http root 684 unidentified). Details,
  diagnostic recipe and next steps in /mnt/home-dev/r/alligs/allig3/.work/eco-tracker/.claude/handovers/a1279589d9b4e9e17.md.
- 2026-11-22 (agent 5): compiler `http` f9cab9f8 (schema 122; two regressions of its record-literal/call-hoist rework
  were reported and fixed on the way: meta.atz `types.map` operand, errs.add grafted tuple part). 17917be4: the `__ost`
  let workaround is gone (`_obinding_new` composes `tr.state_new(())` inline; `bind_wrapping` lost `pre`); destructor
  tests green. The remaining failure class (editor raster-test, http-test, jiff *) was traced with the stake-history
  diagnostic (put/unborrow log per id, printed at root_drop; reverted) to TWO COMPILER behaviours, no eco site:
  (A) `match`/`if` whose every arm ends control: ConstEval adopts `initialScope` (the pre-fork state) and
  `constEvalSeq` still runs `Eval.dropBinding` (the checks) for the scope's entries after `controlEnded`; a temporary
  consumed by the construct in its arms (match base reservation ended by `extract` in every arm fork; a fallible call's
  argument reservation ended in the ok/errs arms) is live in the adopted state → false "outliving" at the seq end.
  raster-tiles `match tiles.at(i) { some -> return, none -> trap }` (id 73 put at 1457, unborrowed in both arm forks at
  1477, live at the 1478 drop); jiff `return offset_conflict_resolve({.., tz})` (id 221 put at the `tz` load, unborrowed
  in three forks, live at the body end 109188).
  (B) `eval.drop_scope(fork=true)` (exit/exception paths) drops `bindingFork()` copies in `dropContext` whose
  `dropView` holds the LIVE lower entries: a dropped field-borrow fork releases its stake through its root's setter on
  the live root's state ("unborrow found" at the drop loc), then the root's own fork is dropped with its copied state
  still holding the stake → false error, and the continuing path lost a live stake. http-test: snprintf (throwing
  extern) landing inside `check`'s if body; stakes 2383/2384 "bound" on the conn root.
  Both need compiler changes (A: no drop checks after control ended, or an adopted state reflecting the construct's
  consumption; B: forked drops resolve setters to the forks being dropped). Awaiting the coordinator.
- 2026-11-22 (agent 4): compiler ebd7e533 (schema 119): `fork` takes `()` again (24daa7ea). loans-test FIXED (8b7e8212):
  the failing step was `branch1`, not `hold` (locexpr prints literal lists only; both steps bind `x`,`r`): see 2.2's
  union-by-id rule. loans-test-err-* (15) each fail for their documented reason (verified by `at-tracker build` of each
  module). 077e0ff4: `tm.find_in` shared by `stake_of`/`_lvl_find` (dupcheck; `--check` otherwise clean, no module
  differs). tests/memory + tests/collections 205/0. FULL SUITE: 5 failures, two tracker regressions (false "dropped
  while borrowed" at a root's drop: editor raster-tiles `tiles.at(i)` + match → "reached" stake outlives `tiles`;
  http-test field borrows "bound" outlive the record borrow across try/if exits) — details, repro commands and a
  design suspicion in /mnt/home-dev/r/alligs/allig3/.claude/handovers/a6d1f629bb7512a06.md. Plus 15 tests/jiff
  jiff-llvm-test-* failures of the same class ("reserved" stake outliving a borrow binding's drop, jiff core module).
  Suite still running at hand-off (.work/tmp/t-all.log); no FAIL in memory/collections/llvm/core/javascript/json*/
  matrix/uv/model before jiff. 2.2's "stake ended in one branch, live in another stays live" is the suspected cause
  for holders that end on EVERY path (match arms, if, try exits, loop bodies): design needed, see the notes file.
  FULL SUITE FINAL: 1543 tests, 393 failed — 370 share one INTERMITTENT compiler JVM-renderer failure compiling
  destructor-sys.atz ("bytecode rendering failed for object(owned type)._iface6_method0: register used before its
  definition", the same bug agent 3 hit; the identical module compiled fine in the dedicated memory run 205/0), which
  then fails every importer fast. Rerun memory to confirm, report to the compiler owner, consider restructuring
  `owned`'s bind body; details in the notes file. CORRECTION: an uncommitted edit NOT by agent 4 (removing the `__ost`/
  `pre` workaround in bind_wrapping/_obinding_new + regenerated destructor-sys.atz) appeared in the worktree during
  the suite and is the cause; `git checkout` of those 3 files restores the committed, passing state.
- 2026-11-22 (agent 3): IMPLEMENTATION COMPLETE AND GENERATED; commits 0861d595, 9cbf913e, 5e5a9113 on `tracker` (details
  + verified facts + the open failure in /mnt/home-dev/r/alligs/allig3/.claude/handovers/a031ad59e3c86031f.md). PROVEN:
  `setter.get` → must_reinterpret(eval.binding → in-language `root_m`) → `tracked()` resolves roots (destructor-test runs,
  destructor-test-err-borrow/-err-loan fail to build as required, lifetimes-test + leveled-test pass: level release over
  `eval.scope_bindings` works). tests/memory: 125/126 pass (`--jobs 2`); OPEN: tests/memory/loans-test.att step "hold"
  (`let x = block(); let r = pend(x)`) gives a FALSE "dropped while borrowed shared ... (bound)" at x's drop: r's drop
  does not end the call_of loan stake on x (compiler drop view verified correct: dropLevel = the dropping entry's index,
  entries below resolvable). Suspects: `_loans_release`/`loans_release` path in obinding.drop, or the loan's root rref
  setter not resolving x in the drop context. Other groups not run yet; `--check` not run yet.
- 2026-11-22 (agent 2): CODING IN PROGRESS, nothing generated/tested. Commits ea5ddbcd (lifetimes.py + borrows.py +
  target_mb.py fully reworked: root_m/holder_m, rref origins, landing roots as loans, `release` over
  `eval.scope_bindings`, reserve/derive fallible, scope_id deleted) and 45d3e6d3 (destructor.py first pass). Detailed
  per-site remaining list (destructor.py second half, tagged.py, lifetimes-sys exports of root_m/holder_m, regenerate,
  lint, tests) in /mnt/home-dev/r/alligs/allig3/.claude/handovers/ae7b1df629c4a209c.md.
- 2026-11-22 (agent 1): survey + design + implementation plan written (this file). No code changed yet. The design
  was NOT confirmed by the owner: 2.3's level verdict (compiler affordance needed; interim body-keyed live lists)
  and 2.1's "landing arms as loans" are this agent's calls, flagged for the coordinator.

## 4. Next
1. lifetimes.py: `root_m`, `rref_t`/`stake_t`/`rstate_t`, rewrite `_lset_borrows` over resolved states, delete
   generation methods/tables, interim `live` by body; `_lbinding`/`latb`/`luref`/`lat` without gens.
2. borrows.py: `origin_t`/`loan_t`/`origin_of`, `lbb`/`lpb`/`lbs`/`lps` with `rstate`, `_merge`+`land`, all
   `cur_gen` sites, drop paths; delete `merge_gen`, `loans_unreserve` (→ plain releases).
3. destructor.py: `obinding`/`osetter`/`oref` rstate, `lvl_rec_t` without gen, `_lvl_*`, oref cast/reassign/move.
4. tagged.py `ubinding`; target_mb.py delete `scope_id`.
5. Regenerate, --check, lint, tests memory/collections, then llvm/core/javascript/json*/matrix.
