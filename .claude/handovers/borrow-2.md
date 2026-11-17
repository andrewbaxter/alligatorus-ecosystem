# Handover borrow-2 (continues borrow-1.md)

## Step 1 (done): core borrows-as-pointers on llvm
- values.atz addr_i gained `rep({xx,key}) -> option(aspect)`: the pointer type's aspect for the target's
  representation keys (llvm: ltype/size/align/zero; `_addr_impl` in llvm_ir.py).
- borrows.py: helpers `has_addr`, `lb_ptr_t`, `lb_addr_er/_m`, `lb_deref_er/_m` (deref = const_eval of
  `graft(p).at(0)`; graft only a let-bound var, grafting an expression fails with "No bound value values").
  lborrow dispatch fallback: operators -> under's (they cast operands), else addr_i.rep, else none.
  cast_from = address; field/raw/set/plain/consume/cast-to-under/lunion(`through`) deref; bind = ptr's bind
  (copy case = deref + under bind); initial_bind = ptr's; lheld removed; h_wrap takes addresses, to_borrow
  (ptr to lb pointee) = the pointer itself as the pointee's borrow.
- destructor.py: oref -> borrow = address of the binding's place; elem_i.use = address of element.
- borrow-ref-test.att PASSES.
## Next: suites (memory, collections, llvm, ...), composite one-slot binding if hit, wasm notes, lint/--check.

## Step 2 (done, uncommitted->committed below): wrappers + fixes
- addr_i: `ptr_type({xx})` (was `()`: a delegating wrapper needs xx), new `is_place({xx,cv})`.
- handle/enum delegate addr_id; target_mb.elem_view (eview) implements addr_i over its under.
- h_wrap: a non-place runtime result (register) is returned plain (no borrow).
- lunion: deref of a code-less base, deref code prefixed to test/extract results (union test ignores base code).
- lborrow answers hash_i/eq_i: under's over the deref'd place.
- Tool: .work/tmp/b2/expr.py FILE.atz ID -> prints the expression. IR of a failing app: build the `-ir` variant
  and cut the `log ...` lines (see .work/tmp/b2/app.ll procedure).
## Next: composite one-slot (orec-test: `r as orec_ref`, r a record with an owned part = lcbinding, ls_comps):
  plan: ls_comps payload gets `place` (option ptr) set by lcbinding.use; lcbinding gets the slot ptr; bind of a
  dropping composite: cast parts, alloca whole, store each part at its GEP, bind each part over an `ls_slot(gep)`
  value (h_store_new takes an ls_slot over without copying), initial_bind passes lparam.ptr.
