# ecojoin handover (eco worktree .work/eco-ecojoin, branch ecojoin; compiler .work/compiler-int a8300973 (schema 116);
# `at` = .work/bin/at-ecojoin, cache .work/cache-ecojoin, one test batch at a time, `--jobs 2`)

## Task (from the parent)
Step 0 merge eco `http` into ecojoin (DONE: 80cba195 merge, 09ad5aaf regenerate; WAT deleted, no WAT exclusions).
Step 1 scope-keyed tracker generations (compiler 6a5eecb5: `fork(scope: long)`, `eval.scope_id(xx)`) — IMPLEMENTED,
WIP commit on top of 09ad5aaf ("WIP: scope-keyed tracker generations, glsl stub folding (regenerated)"), 2 failures left.
Step 2 glsl c5/c7 — stub folding IMPLEMENTED in builders/glsl/glsl_flow.py (`h_flow_fold`): matrix-glsl-c5 and c7 PASS.
Step 3 whole-tree regen + `python3 -m builders --check` exit 0 + black/ruff + full suite `at-ecojoin test --jobs 2 tests`.
Step 4 reorganize into logical commits (values join aspect + target hooks; borrows/lifetimes join + scope-keyed
generations; glsl jump/stubs; tests) — `git reset --soft 09ad5aaf` then recommit in pieces (343d8547..7f310c2c are the
pre-merge WIP commits; the merge 80cba195 must stay a merge commit).

## Generation model as landed (builders/memory/lifetimes.py `_lset`)
- state: `scope_gens: map(str(scope id) -> gen)`, `merges: map(str(branch gens joined by ",") -> {gen, pick})`;
  deleted: curs, gen_body, open_fork_*/open_merge_* (burst heuristics), `event` method and every `_event`/`"event"` call,
  destructor `_lvl_event`, `tm.scope_body` (replaced by `tm.scope_id(e)` = `eval.scope_id(xx)`), `bim0(.., "fork", ..)`
  replaced by `tm.fork_inner(e, iface, inner)` = fork with the method's `arg` (the scope id, a long).
- `cur_gen(scope: long)`: scope_gens or a fresh empty gen registered for the scope.
- `fork_gen({src, scope})`: scope_gens[scope] if present else copy_gen(src) registered for scope.
- `merge_gen({gens, id, scope})`: join = candidate gen list (key); first merge picks the first candidate not `dropped`
  for id (else candidate 0), copy_gen → merges[key]; every merge sets scope_gens[scope] = merged gen. `merge_pick(gens)`.
  borrows.merge_gen helper passes `scope: tm.scope_id(e)`; destructor uses `merge_pick(e.v("mgen_cands"))`.
- `e.ret` inside an `e.seq` inside an `if` arm = "a branch yields a value" error (unlabeled return leaves the innermost
  BLOCK): use if_else/labeled+return_to (bit me twice).

## KNOWN HOLE in the scope model (loans-test: FIXED, commit after e9da1c66)
`Eval.dropContext` (compiler Eval.java:257) runs every binding drop in a FRESH Scope (new id, same body); so do
`eval.scope_nested` hooks (destructor.py:301, llvm_ir.py:5179, js.py:7105). `cur_gen(scope_id)` there = a new EMPTY
generation. Drops use the binding's stored `gen` except `borrows.loans_end(e, loans)` (borrows.py:525) which ends the
owned value's loans in `cur_gen(scope_id)`: in a drop the stake stays in the real gen → loans-test step "result as a
temporary" (`pend(x)` unbound, then x drops): "the value is dropped (owned ptr(void)) while value is borrowed shared
(bound)". FIX: `loans_end(e, gen, loans)` with the gen explicit; callers (borrows.py 1901, 2005, 2011, 3077, 3393, 4061):
drop paths pass the binding's gen (`in_(e, "gen")`/`gen()`), flow paths pass `cur_gen(tm.scope_id(e))`. Audit the other
cur_gen sites for drop/nested contexts: borrows 481 cast_held, 537 loans_end, 628 promote_m, 1574/1643 host fns,
2044/2195 lborrow, 3293 bind, 3374 initial_bind, 3836 payload bind, 4620 call; lifetimes 1810/1813 lown bind, 2579 lat
bind; destructor 770 obinding bind, 997 level bind, 2069 oref cast; tagged 366 bound_of. Rule to apply: an operation on a
bound value uses its binding's gen, a value in flight the scope's.
Also noted: the catch-arrival merge (ConstEval ~1318 `catchFirst.merge(xx, loc, catchRest)`) continues in xx.scope (outer)
but the catch body runs in catchFirst (its gen = the arrival's); merged bindings there carry the merged gen. Not shown to
break anything yet.

## RESOLVED: tests/memory/landing-test `caught` case (2026-11-21)
"try: the body and the catch must both yield a value or neither" had nothing to do with the tracker or the carry:
a `seq` NEVER yields a value (ConstEval.constEvalSeq: `lastVal` is never set, the last statement's value is
discarded like any other; the no-value semantics of 2026-09-17). `caught_landing` built the try body as
`e.seq(if_only(throw), tried)`, so the BODY had no value while the catch (`a as ref`) had one. Probes: const body +
const catch failed identically (so no borrow involved); valueless body + const catch failed (so the catch kept its
value). Fix (test only): the body is `labeled("__c", seq(if_only(throw), *stmts, return_to("__c", value)))`;
`caught_landing(*tried)` takes the statements and the value; `catch_inner` passes `*block("c"), blk_ref("c")` and
now fails for the intended reason (the carried borrow outlives `c`: "the value is dropped ... while borrowed").
landing-test and landing-test-err-catch-inner pass. The "catch arm's borrow carry" path (exit_value → values.carry →
lborrow carry_i) was never broken; the catch-arrival scope note above stands as a note only.

## RESOLVED: tests/collections/orec-test `lftmp` step (2026-11-21)
"value used mutably while value is borrowed mutably (by owner use)": `x = block(); idf(x); idf(x)` (lifetime function
results as unbound temporaries). The discarded result's drop (lborrow `drop_i.drop`) ended its loans with
`release_all()` = `loans_end` in `cur_gen(tm.scope_id(e))`, but the compiler drops a value in `Eval.dropContext` (a
fresh scope): that generation is empty, the loan stayed live in the statement's generation. Same hole as the
destructor's owned temporary (e305fd34). Fix: borrows.py `loans_unreserve(e, loans)` (tracker `unreserve` per loan
id: every generation holding it) used by the lborrow value drop and the destructor owned value drop (the inline loop
of e305fd34 replaced). `loans_end` (current generation) stays for values consumed IN FLIGHT (conversions, call
arguments, operands, plain reads: the live scope). Rule: a drop never reads `cur_gen(scope_id)`.

## glsl c5/c7 (matrix-glsl-c5/c7: ClassCastException Opt$None→Opt$Some)
Root cause (by protocol reading, ConstEval labeledConsume 2216-2370): a VALUED return site exits to a per-site stub
JumpKey (`exit(dest=stub_i)` at the site; at the landing `land(stub_i)` + `exit(level.end, joined arm)` per site,
emitted after the body, then `land(level.end)`); a valueless return goes to level.end directly. On glsl the stub's
`land` is a `land` ginst followed by `exit end` — never fall-through from the site, not a loop break/continue, not the
function end → h_flow_exit_kind "outline" → outline code expects the stub label's block region, which does not exist
(the Opt unwrap). Fix landed (untested): `h_flow_fold` in glsl_flow.py, run first in `h_resolve`: a landing with
exactly one exit to it whose region (next instructions, kinds s/decl) ends in an exit of ANOTHER label is a stub: the
site's exit becomes [decl <stub label> = <site value> (when the stub landing is typed)] + the region's statements +
its exit; the stub region is deleted; repeat until none. glsl-es-3.00.atz regenerated. Run tests/matrix/matrix-glsl-c5.att
and c7 (and tests/matrix, tests/css, tests/web once).

## Results so far (new compiler, post-merge, scope model)
tests/memory: 126 tests, 125 ok after the destructor fix (loans-test ok), FAIL landing-test (caught only).
matrix-glsl-c5/c7 ok. Not run: the rest of the suite; `--check` not rerun since e9da1c66 (destructor-sys.atz
regenerated and committed; regenerate the whole tree + --check before the suite).
Lint clean (black -l 120, ruff) at the WIP commit. `--check` not rerun since the WIP commit (regenerate+check again).
Concern to REPORT (not fix): compiler dropScope(fork=true) (eval.drop_scope, coro.py glue_of) forks into xx.scope.id()
= the CURRENT scope, so the glue's speculative drops now land in the live generation (double release later: counts go
negative, lifetime checks after an await are weakened). Old model also leaked (event moved the body's current gen).
A fresh scope id for those forks would fix it compiler-side.
