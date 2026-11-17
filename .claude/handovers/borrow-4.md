# Handover borrow-4 (continues borrow-3.md)

Scope: (1) union payload layout on llvm contiguous (lead decision), (2) h_wrap refuses dropping temporaries.

## Step 1 (done): contiguous union layout on llvm
- union-llvm: pt = (i32, storage) where storage = lt_arr(i<8*maxalign>, ceil(maxsize/maxalign)) (none if every
  variant is unit). `pooled` = some([0]) per payload variant, none for unit. wasm keeps the pooled layout (union-wasm.atz
  and option-*.atz regenerate byte-identical).
- llvm_ir.py: `_union_defs/_union_impls`, exported UNION_EXPORTS = union_storage{xx, elems} -> ty,
  union_store{xx, loc, ty, cv: option(cve)} -> eresult(cve) (h_ssa payload, store into a slot of the storage type, load
  the storage whole; none -> zeroinitializer), union_view{xx, loc, ty, cv} -> cve (storage place -> ls_mem(ptr) typed
  as the payload: a place; register -> spill + load: a register). Exports must be added in THREE places (defs loop and
  the two `+ tm.FLAT_EXPORTS` lists at the module end).
- lt_arr gained size_i/align_i (`_arr_layout`) and zero_i when its element has one (dispatch conditional, `_zero_impl`).
  Needed: a union (pt with an array) as a tuple component / option element (option pools need a zero).
- tagged.Shape has a `join(e, ty, parts)` hook (wasm/option: flat_join; union-llvm: union_view of part 0).
- union.py: `_shape(kind)`, `_ctor_llvm` / `_ctor_pooled` / `_ctor_tuple`, `_stored_lets/_variant_stored/_storage`
  (llvm) vs `_pooled_lets/_variant_pooled/_layout` (wasm).
- union-test-err-nozero removed (premise "a pool slot needs a zero" is wasm-only now; llvm arrays as payloads are fine):
  the llvm union-test app declares a union over an llvm array instead (registry entry and .att/.atz removed).
- orec-test passes; orec-test-err-ubwmv/-ubfmv fail to build for the right reasons (move out of a borrow refused).

## Step 2 (done): h_wrap soundness
- borrows.py h_wrap: a runtime temporary (not a place) reached from a root whose type drops (drop_i) is an error
  ("borrow: a temporary T (which drops) reached through a reference is not a place: a borrow needs a place"); plain
  non-dropping temporaries stay plain values. Gotcha: in a fn_fails body use `tm.fail_err` as a statement, not
  `must(err_cve(...))` (that yields a value: "if: a branch yields a value but there is no else").

## Gotchas
- Setting a record field holding a `code` value fails ("Type code does not implement AspectSet"): use an option/let.
- Logs of runs: .work/tmp/b4/*.log

## Step 3 (done): option-llvm contiguous too
- inarybay's "temporary {0: i32, 1: array(i64, 2)} is not a place" was an option(union) payload: option-llvm flattened
  the union into leaves (no place). option-llvm now stores the element whole in one storage part (slots =
  [union_storage([elem])], spool = some([0]); `none` zero = lt_arr zero). The element-zero requirement of option.type
  stays (API contract) on both targets. Shared helpers in tagged.py: storage_view / storage_store / storage_type.
- core run (memory, collections, llvm non-wasm + option/union wasm): all pass except union-test-wasm (pre-existing
  "not a wasm type: ref", expected on this branch). Log .work/tmp/b4/c5.log.

## Step 4: results + regen
- model + http run (.work/tmp/b4/m2.log): 71 tests, only http-test fails: 5x "pointer offset must be an integer"
  (lt_ptr at_place with a borrowed-int index; not in this scope). All inarybay-llvm (formats + network, the former
  free() crashes too) and themodel-llvm pass.
- `python3 -m builders --check` found stale wat-2.0 / enum-wasm / handle-wasm (from ff265e3) and the union-test-err-*
  apps (union_test.py change): regenerated.

## Step 5 (done): cleanup + final run
- llvm no longer uses the flattening functions: llvm_ir.py's FLAT target (flat_defs/flat_impls, FLAT_SCALARS, the
  flat_* exports) removed; `_flat_int` renamed `_int_of_spec` (used by union_storage). wasm keeps tm.flat_*.
- Final run (.work/tmp/b4/f1.log): memory + collections + llvm + model + http, non-wasm: 172 tests, 1 failed:
  http-test (5x "pointer offset must be an integer": lt_ptr at_place index that is a borrow of an int; lead's fix
  idea in borrow-3.md). `python3 -m builders --check` clean before the cleanup (rerun after it: see below).

## Next (for the following agent)
- http-test pointer offset; level refs `lat` as pointers; wasm (union-wasm/option-wasm keep the pooled layout: a
  wasm payload that is a composite has no place either, same fix needed when wasm gets addresses); squash done.
