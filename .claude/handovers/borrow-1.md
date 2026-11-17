# Handover: borrows as pointers (llvm) — ecosystem worktree /mnt/home-dev/r/alligs/allig3/.work/eco-borrow (branch `borrow`)

Task: see docs/borrow-pointers-2026-11-17.md (in /mnt/home-dev/r/alligs/allig3/docs). Make lifetimes `lborrow`
(ref/mut) a pointer to its place on llvm; acceptance tests/memory/borrow-ref-test.att + llvm suites green; commit
on `borrow` ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Wasm: do NOT implement; report what
it must provide.

## Verified facts
- Baseline (before any change): `at-borrow test --jobs 2 tests/memory tests/collections tests/llvm` = 128 tests, only
  borrow-ref-test.att and borrow-ref-test-wasm.att fail. 66 s. Log: .work/tmp/borrowlogs/base1.log.
- `at-borrow build code/memory/borrow-ref-test.atz` takes ~13 s; output includes a huge base64 artifact: pipe through
  `grep -v artifact` / tail.
- Worktree had pre-existing uncommitted: builders/registry.py (+2 lines registering borrow-ref-test{,-wasm}),
  untracked builders/memory/borrow_ref_test.py, code/memory/borrow-ref-test*.atz, tests/memory/borrow-ref-test*.att
  (these belong in the commit).

## Done so far (uncommitted)
- builders/core/values.py: new aspect `addr_i` {`addr({xx,loc,cv}) -> eresult(cve)`, `ptr_type(()) -> type`},
  id `addr_id`, exported `addr_i`/`addr_id`, docstring updated (deref_i line no longer mentions destructor).
- builders/llvm/llvm_ir.py: `_addr_impl(e, x, obj)` (before `_struct_parts`), called for lt_tuple, lt_struct,
  lt_ptr, lt_int, lt_float, lt_arr; `lv(e, "addr_id")` added to the six dispatch lists; "addr_id" in the module lets.
- Regenerated values.atz + llvm-ir-22.atz (`python3 -m builders values.atz llvm-ir-22.atz`: the generator takes
  bare FILE NAMES, not code/ paths); borrow-ref-test.atz still builds (behaviour unchanged, test still fails).
  Nothing in lifetimes/destructor uses addr_i yet.

## Design decided (from reading the code)
- llvm: lval sources ls_ssa/ls_mem/ls_comps. `addr` = if `_lv_is_mem(lval)`: `_lval_new(ptr(outer), _lv_mem(lval))`
  (no code; same as llvm `addr_of` at llvm_ir.py ~11315), else error (not a place). `ptr_type` =
  `e.mb.as_(mk(e,"lt_ptr",e.p("pointee",outer(e))), ty(e))`. Add helper `_addr_impl(e,x,obj)` next to `_zero_impl`
  (~3303) and call it for lt_tuple, lt_struct, lt_int, lt_float, lt_ptr, lt_arr; add `lv(e,"addr_id")` to their
  `e.aspect_dispatch(...)` lists (lt_tuple ~2617, lt_int ~8960, lt_float ~9270, lt_ptr ~9545, lt_arr ~9830,
  lt_struct ~10095) and "addr_id" to the `for vid in [...]` module lets (~4915).
- borrows.py (lifetimes): lborrow VALUE = pointer. New helpers: ptr type of under via addr_i.ptr_type; `deref` =
  retag borrow cv to ptr type, const_eval_in(stage(tm.ptr_at(e, e.mb.graft(p), e.n(0)))), retag result to under;
  `addr` = lookup addr_i on cve_type(place), call addr, retag to the lb type.
  - Producing a borrow from a PLACE (was retag place->lb): h_wrap owner_m case (~1302), owner_ref_m case (~1333),
    general case (~1396: drop the view_i `rv`, address r itself), lborrow cast_from (~1731, drop cfv view),
    destructor elem_i.use (destructor.py ~1540), oref cast to borrow (destructor.py ~1910-1921: addr of cv, not view).
  - lb->lb stays retag (h_wrap lb_m case, reborrow ~1856, upcast via view/owner-over ~1888/1905, func_builder ~3300).
    Upcast via cast_value(dest_under, deref(cv)) yields a non-place: needs addr -> likely error; check usage.
  - Consuming (was retag lb->under) becomes deref: delegate_field (add a param so lborrow passes deref, destructor's
    oref keeps retag), raw_method self (deref at field time), cast to under (~1943), plain (~1982), set (~2100,
    ~2132: deref then retag to owned), consume_dynamic (~2355), lunion test/extract base (must deref base).
  - bind: declared/owned/dropping -> bind the POINTER (ptr type's bind, value retagged to ptr type) wrapped in lbb
    (lheld no longer needed); non-declared plain non-dropping derived ref -> deref + under's bind (a copy, as now).
    initial_bind -> ptr type's initial_bind over `retag_slot(ptr type)`. lbb.use: retag ptr-typed use -> lb (keep).
  - dispatch fallback: currently `type_aspect(under, key)` (line ~1672) -> must be the POINTER type's (llvm asks
    `ltype` of lborrow values in h_ssa/h_mat; size/align/zero must be ptr's), BUT operators (19 ids:
    add and bit_not div eq ge gt le lt mod mul neg ne or shl shr sub ushr xor; binary (xx,loc,base,reference),
    unary neg/bit_not (xx,loc,base)) and hash_i/eq_i must go to under over deref (implement wrapper objects that deref
    base then call under's aspect). llvm ops cast operands via h_operand (cast_value to the op type) so a borrow
    base reaching under's op also works via lborrow cast_to(under)=deref.
  - If under lacks addr_i (wasm, dynamic): return errors "cannot borrow: no address (values.addr_i)".
- Level refs (lifetimes set `at`/L<i>, lown, luref in lifetimes.py) left as representation-of-under (owner cannot be
  reassigned/moved while they live). Mention in report.
- Risks to check by tests: composite bindings with dropping parts are `lcbinding` (parts in separate allocas, use =
  ls_comps) -> no address -> borrowing them fails (design issue to report if hit); h_wrap on register results
  (method results with mr_borrow, e.g. pointers from container get) -> no address.
- wasm must implement addr_i (addr + ptr_type) on its value types (bindings in linear-memory slots).

## Next steps
1. (done) llvm _addr_impl; 2. borrows.py changes above; 3. destructor.py oref/elem changes; 4. regenerate
   (`timeout 3000 python3 -m builders code/core/values.atz code/llvm/llvm-ir-22.atz code/memory/lifetimes.atz
   code/memory/destructor.atz code/memory/borrow-ref-test.atz`), build borrow-ref-test, run it; 5. suites; 6.
   `python3 -m builders --check`; 7. commit.
