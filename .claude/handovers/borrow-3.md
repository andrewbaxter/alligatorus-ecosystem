# Handover borrow-3 (continues ac83d5b5bcd4a0fb7.md)

## Debug technique (works well)
- Compile-time logs: `e.call(e.mb.log(), e.cat(e.s("DBG ..."), ty_desc(e, T)))` as a statement (NOT inside an
  expression seq: a seq has no value). Add a log in llvm `lmod.fresh_n` (`DBG fresh N`) to interleave fresh-number
  allocation with the borrow logs: tells which step created a missing/duplicated %tN. Patch with all debug logs:
  .work/tmp/b3/dbg-with.patch. Logs show in `at test` output (grep -o "DBG.*"); remove before running -ir tests.
- Regen of lifetimes.atz ~5 s, llvm-ir-22.atz ~15 s, union-llvm ~3 s.

## Step 1 (done, committed): code duplication from Python macro args
- ROOT CAUSE of llvm-exc-test(-ir) "use of undefined %tN": `_lunion_impl` extract did
  `after_deref(call("extract"))` and after_deref reads its argument twice (code + value) -> extract evaluated twice:
  code of one evaluation, value of the other. Fixed (let-bound). lb_addr_er / lb_deref_er also read `cv` twice
  (callers passed cast_value(...) expressions): both now let-bind their input.
- llvm-exc-test + -ir pass. union-test, iface-tagged-test now compile but segfault (139). enum-test still has
  duplicate %t131.

## Step 2 (done, committed)
- enum-test dup %t: lunion handed the deref'd base WITH its gep code to the under's aspect, and enumeration's test
  grafts its base (carrying the code into the result) -> code twice. Now `bb` = code-less place, deref code prefixed.
- union-test / iface-tagged-test segfault: tagged.py's bound-union cast to a borrow type retagged the place (old
  rep); now `lb_addr_er` (the address). Regenerate union-llvm/option-llvm (+ wasm) after tagged.py edits.
- Core run (memory, collections, llvm): only orec-test{,-err-ubfmv,-err-ubwmv} fail (non-wasm). Log .work/tmp/b3/s1.log
- IR of an app test: `.work/tmp/b3/ir.sh NAME.atz DIR` (needs the uncommitted DBGTMP switch in builders/root_mode.py:
  DBG_IR=1 -> IR mode; NEVER commit root_mode.py). Then `clang -O0 -g -fsanitize=address X.ll` gives the crashing fn.

## Step 3 plan (composite one-slot, llvm) -- in progress
- ls_comps payload becomes `lcomps{parts: list(cve), place: option(str)}` (place = the composite binding's one slot).
- new lval source `ls_slot(ptr)`: a part value already stored at its slot (a gep of the composite's place);
  h_store_new ADOPTS it (no store, mem(ptr)); every other reader panics (ref/mem) -> no silent copies.
- lt_tuple bind (dropping branch): place = ls_slot input's ptr (nested part) or a fresh mod.slot(outer); each
  component cast to its elem type, stored at gep(place, i), bound through its type's bind over ls_slot(gep).
- lcbinding gets `place` (target_mb.composite_binding: optional place field, comps_of(ty, uses, place)); fork/
  merge/setter keep it; initial_bind: place = lparam ptr. settle/view bodies keep the place.
- _addr_impl/is_place: comps with a place -> ssa ptr(outer) = place.
- IMPLEMENTED (uncommitted at time of writing, see git log): lcomps payload, ls_slot, h_bind_parts (llvm_ir.py),
  _lv_place + _addr_impl over comps place, target_mb composite_binding(place_t), view_body/settle_body/comps_drop
  take `parts_of` (wasm passes identity), coro.py slot arms. llvm-ir-22.atz compiles.

## Step 3 status (committed WIP "composite binding ... one slot")
- orec-test-err-ubfmv / -ubwmv PASS. orec-test now fails later: expr 186568 (orec-test.atz): "a union holding that
  union borrowed whole, matched and the payload matched again". The outer union's payload (the inner union, a
  composite) is rebuilt by flat_join from the outer's POOLED leaf slots -> ls_comps WITHOUT a place -> h_wrap's
  owner_m branch `lb_addr_er` fails ("a temporary {0: i32, 1: ptr(i8), 2: i32} is not a place").
  DESIGN ISSUE (needs a lead decision): a union payload that is a composite has no address of its own layout when
  the union pools its leaves by type (collections/tagged.py + union.py layout). Options: (1) a payload that drops
  is stored contiguously as its own struct inside the union (layout change, no pooling for it); (2) borrowing such a
  payload is refused (test changes); (3) ... The same error class appears in inarybay-llvm network tests
  (temporary {0: i32, 1: ptr(i8), ...} unions) and http-test ({0: i32, 1: i8, 2: ptr(i8)}, {0: i32, 1: ptr(i8)}).
- inarybay-llvm formats tests: 8x runtime "free(): invalid pointer" (status 134) -- not investigated yet
  (use .work/tmp/b3/ir.sh NAME.atz model + clang -fsanitize=address to find the function).
- Model+postgres run before step 3: .work/tmp/b3/s2.log (71 tests, 16 failed: all inarybay-llvm; postgres-test,
  themodel-llvm pass). Core run after step 3: .work/tmp/b3/s3.log.
- http-test: error expr ids are in other modules (not http*.atz/uv); find the source module by grepping the ids in
  each imported .atz (expr.py). Lead said: bind the temporary tuple first in the http library; lt_ptr at_place must
  cast a borrowed int index (cast_value to the int type, which derefs).
- Not done: level refs `lat` (L<i>) as pointers (lead decision), wasm (expected failures), `python3 -m builders`
  (all) + `--check`, squash. builders/root_mode.py has an UNCOMMITTED debug switch: `git checkout` it before --check.
- lt_ptr at_place index (llvm_ir.py ~10020, label "__pai"): an llvm index value whose type is not `lint` (a borrow
  of an int: its ssa is the POINTER) hits "pointer offset must be an integer". Fix idea: read the value through
  values.atz `plain_i` (lborrow implements it as the deref) or cast_value to the borrow's under before ssa.
- SOUNDNESS: orec-test-err-ubwmv / -ubfmv now BUILD (must fail): the payload record of a borrowed union is a
  place-less ls_comps (pooled leaves), so h_wrap's general branch returns it PLAIN (borrow-2's "a non-place runtime
  result is returned plain") and `it as rec_t` moves an owned payload out of a shared borrow. Same root as the
  pooled-payload design issue above; h_wrap's plain fallback must not apply to values that drop.
- Core run after step 3 (.work/tmp/b3/s3.log): non-wasm failures = orec-test, orec-test-err-ubfmv, -ubwmv.
