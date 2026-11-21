# ecojoin handover (eco worktree .work/eco-ecojoin, branch ecojoin; compiler .work/compiler-int eb0b3f42; `at` = .work/bin/at-ecojoin)

## Task
Adapt the ecosystem builders to the compiler's "merge then cast" landings: target hook `join(xx, loc, arrivals) ->
eresult(types.join_result)` (`eval.join_result(join, anchor: option(long_box))`, `eval.join_default`), replacing
arrive_value/values.atz land_i. WAT (builders/wasm/wat.py) is NOT to be implemented; WAT tests (tests/wasm,
*-wasm.att, json-echo-dynamic/echo.att which imports wat-2.0.atz) are expected to fail: exclude and list them.

## State of the branch (commits on ecojoin)
- 343d8547 WIP: values.join_i/join + target join_hook + lborrow/lat join_i + landing tests (see git show --stat).
- (this session) vec-test: `vec-test-err-temp` deleted (obsolete: `if c { v.at(i) } else { -1 }` is now an i32 by
  eval.join_default, the element borrow converting to its under; the uncast forms are positive checks in vec-test);
  glsl `jump` hook implemented as an argument-less `exit_inst` of the destination (laid out by h_resolve); handover.
- Lint clean (black -l 120, ruff). `python3 -m builders --check` was exit 0 before the glsl/vec regeneration; rerun it.

## decl_mut ROOT CAUSE (landing-test `decl_mut`, the only memory failure) — needs a COMPILER decision
Traced with a temporary tracker trace (lifetimes.py `_tr` into an lset `trace` string appended to the conflict
error; all reverted). Sequence for `m = if n == 1 { raw_ref(a) } else { b as mut }`:
  reserve gen=7 root=b kind=mut id=4            (arm 2 evaluated: its gen is 7, the body's current)
  cast held=none dest_held=5 (arm 1's unchecked value cast to the join: nothing to adopt; RETAGGED to the join type,
                              which names origin b, held 5)
  cast held=5 dest_held=5 same_held=y          (llvm exit_value's `_operand(join, cv)` self-cast of arm 1's value)
  use_check gen=7 root=b kind=ref except=5 "borrow cast"  -> conflicts with 4 (arm 2's live mut reservation)
So: the compiler casts arrival i "in arrival i's scope" AFTER all arrivals were evaluated, but the tracker's notion
of the current generation is per BODY (`cur_gen(scope_body)`, set by fork/merge bursts and events): during the
post-evaluation casts/exit_values of arm 1 it is arm 2's generation. Arm 1's operations (the join-typed value's
self-cast and its carry/promote) are checked against arm 2's state. The hypothesis in the old handover (cast not
releasing the arm's reservation) is WRONG: arm 2's cast does adopt 4 into 5 and release 4 — it just runs after arm
1's checks. Nothing in the ecosystem can know which arrival scope the compiler is in: `eval.scope_body` is the only
scope identity exposed, `Binding.bindingFork()` gets no scope, and only sibling arrivals' reservations are ever live
in the wrong generation (so ref/ref cases pass by luck). `bstakes` is global per id, so the merge does not lose the
join's stakes (decl-move-b fails correctly: "moved while borrowed shared ... bound").
Proposed fix (compiler): key tracker generations by the compiler's Scope identity: expose `eval.scope_id(xx)`
(Scope already has `id`) and pass the forked scope id into `Binding.bindingFork(...)`, so fork_gen maps scope id ->
generation copy at fork time, merge_gen (has xx) maps the continuing scope id -> merged generation, and `cur_gen`
takes the scope id; this deletes the burst heuristics (open_fork_*/open_merge_*). Ecosystem-only alternatives
considered and rejected: exempting sibling reservations via the join type (hides the wrong generation, adopt's
conflict check and stake registration still in the wrong gen); doing the adopts in join_i (not the cast; mut joins
then conflict with their own stakes).

## Test results this session (JOBS=2, cache .work/cache-ecojoin)
- tests/memory (125 non-wasm): 124 ok, 1 FAIL landing-test (decl_mut above).
- collections/core/llvm/javascript/json-echo/json-echo-dynamic/json-js/json-two/numeric (188): 186 ok;
  vec-test-err-temp (fixed: deleted), json-echo-dynamic/echo (WAT import: excluded).
- matrix/css/web (482): 436 ok; 46 glsl failures "glsl target: jumps are not supported" -> glsl `jump` hook
  implemented; rerun: 44 of those ok, matrix-glsl-c5 and matrix-glsl-c7 STILL FAIL (below). vec-test,
  vec-test-err-cast, vec-test-err-set ok after regeneration.
- Not run yet: jiff, model, ormning, platform, sqlite, uv, http, editor, merman, net, postgres, synth, wasm32, hello-wasi
  (full suite once, excluding tests/wasm and *-wasm.att, still to do).

## OPEN: matrix-glsl-c5 / c7 (per-site stubs on glsl)
Build dies with `uncaught java.lang.ClassCastException: Opt$None cannot be cast to Opt$Some` in generated code
(Functions$0_627_0._34 <- ._35 <- SourceObject$0_627_0_6._12 <- ._44 <- Functions$0_627_1._6 <- EvalRoot), QExprId
source 627 expr 13720 (compiler expr ids are not the builder's node ids: c5's builder has 393 nodes). Failing cases
have CONST return sites to a labeled landing from inside an `if` (c5: `if x>1 { return b 10 }; return b 20`; c7:
if-arms returning 1/2, and a loop body returning 2); c6 (variable site inside a loop -> `break`) and c2/c3/c4 pass.
Hypothesis: the new per-site stub layout [body][land stub1][exit end][land stub2][exit end][land end] gives
glsl_flow's h_resolve exits whose destination (a stub) is neither fall-through, loop break/continue nor function end,
so they are classified "outline" (h_flow_exit_kind), and the outline code (h_flow_outline/_def_outline ~894-1100)
expects the label's BLOCK region, which a stub label has none of -> `_lbl`/region option unwrapped on none. Verify by
reading glsl_flow.py 894-1010 and `info.region`; fix inside the glsl target's layout (a stub lands right after the
block it belongs to: treat exits to a stub whose landing follows the enclosing block's end like exits to that block).
The js target handles the same shapes (matrix js all pass; its `exit` stores into a var and `break`s).

## Next steps
1. Decide decl_mut with the user (compiler change above); then run landing-test.
2. Fix glsl c5/c7 (above), regenerate glsl-es-3.00.atz, rerun tests/matrix/matrix-glsl-c5.att c7.
3. `python3 -m builders --check` exit 0, black/ruff, full suite once excluding WAT tests (report count + list).
4. Reorganize into logical commits (values join aspect + target hooks; borrows/lifetimes join; tests) — not done:
   the WIP commit 343d8547 is still one commit.
