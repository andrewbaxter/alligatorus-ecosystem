# mema-2 handover (eco worktree .work/eco-mema, branch `mema`)

Wrapper `.work/bin/at-mema` = compiler `splitfix` (.work/compiler-splitfix, cache schema 104, cache .work/cache-mema).
Tools as in mema-1.md (regen.sh, exprpath.py, x-zz.att trick).

## Done (commits on mema, after 6fef7d5b)
1. 24046807 merge `memsys-catch` (catch-binding contract). Conflicts were only the generated llvm-ir-22{,-wasm32}.atz:
   regenerated (glsl/js/wat were already up to date from the branch).
2. 0f0b75d9 decision (2): h_wrap's no-value exit is `panic` (unreachable by design: field/element accessors,
   borrow-returning methods and union extract all yield a value; a payload-less variant's is a unit value). The
   ffa31e36 loan-ending there removed; the loans-test match steps cover the reached plain path.
3. 0f0d24a6 item 4: App.export queues an editor's own exports (finish defines them after the protocol's).
   editor-canvas-test exports tex_set_n/tex_sub_n; the check calls each with the right length then (own page) one byte
   less -> "RuntimeError: unreachable". editor-ui-test: doc_ptr copy stays while an undo level is applied (L13).
   NOT verified for sensitivity against the pre-f8fe304b doc_ptr (store bytes) -- the old store buffer could keep
   the old bytes after being freed.
4. b8079e21 M5: box.py declare/define split. `declare_h({xx,loc,elem,floor})` (internal), exported `h_declare` (floor
   none), `h_define({xx,loc,decl,elem}) -> new wrapper`, exported `bdecl.type` (accessors type/ref/mut/own/elem/pelem/
   floor/name/m_elem/free_dep [+clone/count | +read/write/guard types]). `type(elem)` = declare_h + h_define.
   h_define takes the FINAL element (owned union over the declared view): new/free cast the block to ptr(final)
   (`pfin`), get() reads the declared element. Owned type via destructor `h_type` + `owning_of` (as c_owning).
   themodel-llvm: boxes -> bdecl, box_news -> new wrappers, box(...) calls new; boxinfo/box_destroys/malloc gone;
   ("model","themodel_llvm") removed from SYS_IMPORTERS. Readers at(0) -> get().
5. inarybay-llvm nodes `_unboxed`: get() is an element use (eview: never bindable), so the payload
   binding casts it to the net's `lent` type (lifetimes.ref of a dropping struct). Fixed the 3 DNS tests.

## Results (all .att incl. -err/build_fail, --jobs 2)
collections 57, javascript 14, json-echo 49, json-two 7, llvm 15, wasm 16 (before M5; none import box);
memory 52, ormning 77 (after M5); model 70, wasm32 21, editor 10, merman 2, web 5, postgres 1 (final). 0 failures.

## Open
- A boxed UNION in themodel: box declared over the view, get() yields the view; no test boxes a union (Node/A/Label/
  Part are structs). `_unboxed`'s cast to `lent` (ref of the owned union) from a view element is untested.
- Error label for h_define checks is `<variant>.type` (shared by the const fn and the exported host fn).
