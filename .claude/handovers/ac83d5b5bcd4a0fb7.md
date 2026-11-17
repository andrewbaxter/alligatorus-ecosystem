# Handover ac83d5b5bcd4a0fb7: borrows as pointers on llvm (continues borrow-1.md, borrow-2.md)

Worktree /mnt/home-dev/r/alligs/allig3/.work/eco-borrow, branch `borrow`. Read borrow-2.md first (what is done,
helpers, tools). Task brief: lead's prompt (borrow pointers design doc + decisions: one-slot composites, ptr results
are the borrow, level refs, no JVM work, wasm follow-up).

## State
- Commits on `borrow`: aeabb13 (prev agent), dbf0f3b, + "WIP ... wrappers delegate addr_i ..." (all WIP: squash at end).
- UNCOMMITTED/UNGENERATED: builders/memory/borrows.py `lb_deref_er` now derefs a CODE-LESS pointer and prefixes the
  input cv's code (fixes "multiple definition of %tN" in enum-test and probably "use of undefined %tN" in
  union-test / iface-tagged-test / llvm-exc-test). Regenerate `lifetimes.atz` and rerun those tests.
- borrow-ref-test.att PASSES (llvm).

## Last full llvm suite run (before the deref fix): .work/tmp/b2/s3.log
Non-wasm failures: enum-test (dup %t), iface-tagged-test + union-test (undefined %t: deref code), orec-test,
orec-test-err-ubfmv, orec-test-err-ubwmv (composite one-slot missing: `r as orec_ref` on an lcbinding = ls_comps),
http-test ("llvm: a temporary {0: i32, 1: ptr(i8), 2: ptr(i8)} is not a place" + "pointer offset must be an
integer": a borrow of an int used as a ptr index: lt_ptr at_place checks `lint` on the index type, which lborrow no
longer answers (only rep aspects) -> at_place must cast the index to an int (cast_value derefs), or the http code
must read the value). Rest of that run: check the log tail (jiff/matrix were still running when written).

## Next steps
1. Regenerate lifetimes, rerun failing tests; commit.
2. Composite one-slot (lead decision): plan in borrow-2.md. Sites in llvm_ir.py reading ls_comps payload: 1196
   (_component_cvs), 2075-2095 (h_parts_once rebuild: keep place), 2368 (_field_of_components), 3008 (tuple set),
   6097 (h_mat), 7974-8006 (lval ref/mem/is_mem), 6348 (desc); constructors `_lval_comps` (literal: no place),
   target_mb.composite_binding (shared with wasm `wcbinding`; llvm `lcbinding` constructed at 2875 (initial_bind:
   ps.ptr is the slot), 2941 (bind), h_param_plain 6246). `_addr_impl`/is_place: comps with place -> its ptr.
   Bind of a dropping composite must keep each part's BIND semantics (lborrow registration, owned loans) but store
   in place: proposed lval source `ls_slot(ptr)` (= mem everywhere; h_store_new takes it over without copying).
   h_param_plain (and lt_tuple initial_bind's "no view" branch) is likely dead now (lborrow initial_bind uses the
   ptr type): remove if so (lint zero).
3. http failures; then remaining suites; `python3 -m builders` (all) + `--check`; squash commits; report.

## Findings to report
- JVM/dynamic: none of the 242 test modules with "dynamic" in tests/ imports lifetimes.atz or destructor.atz
  (transitive import closure, script .work/tmp/b2/closure.py). No Java change.
- Level refs: `luref` is the owner binding's use (a place: fields write the owner); `lat` (L<i>) binds a COPY
  (bind_wrapping -> under's bind) and delegates fields without a kind check, and neither has a set aspect (no
  replacing). So a field assignment through an `L<i>` binding of a by-value under writes the copy: needs a lead
  decision (make lat a pointer, or refuse writes through it). Not changed; docstring not yet written.
- wasm must provide (values.atz addr_i on every wasm value type, through wrappers' dispatch): `addr({xx,loc,cv})`
  (address of a place, error for a register/literal), `is_place({xx,cv})`, `ptr_type({xx})` (wasm ptr over the
  type, whose `at(0)` is the place), `rep({xx,key})` (ptr type's aspects for wasm's representation keys: wasm type,
  size, align, zero). Bindings ever borrowed need linear-memory frame slots; composite bindings one slot (same
  ls_comps place design). wasm tests now fail with "has no address" / "not a wasm type: ref ..." as expected.

## Update (end of this agent)
- Full run s3.log: 714 tests, 137 failed; non-wasm failures 35: collections 6 (enum, union, iface-tagged, orec x3),
  llvm 2 (llvm-exc-test{,-ir}), model 25 (themodel-llvm + all inarybay-llvm: clang errors), http-test,
  postgres-test (clang). uv, sqlite, net, jiff, matrix-llvm: all pass.
- Deref fix (code-less pointer, input code prefixed) is regenerated + committed, but did NOT fix the clang errors.
  llvm-exc-test-ir IR (.work/tmp/b2/app.ll): in a `match` on a borrowed union, the test branch is now right; in the
  extract branch the payload's binding stores `%t48` whose defining instructions (%t47 = gep at(0) of the payload
  place, %t48 = its load: the copy-bind's deref + h_store_new) are missing: code of the copied-borrow bind path
  (lborrow.bind `copied` case: under_bind over `lb_deref_m(...)`) or of the extract wrap is dropped somewhere. Start
  there (compare with enum-test "multiple definition of %t131": some code is emitted twice elsewhere).
