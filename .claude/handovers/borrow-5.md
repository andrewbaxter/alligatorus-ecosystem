# Handover borrow-5 (continues borrow-4.md)

Scope: http-test, level refs `lat` as pointers, all llvm suites, full regen + --check.

## Step 1: borrowed index / conversion source (done, uncommitted at first)
- values.atz gained `under_i` (`under(()) -> type`, id `under_id`): answered by lborrow (borrows.py) = its under.
- target_mb.read_ref(e, cv) -> eresult(cve): a value whose type answers under_i is cast to its under (lborrow's
  cast_to under = deref + use tracking); else as it is. Used by llvm h_gep_index (lt_ptr at_place key), lt_ptr `add`
  (`__pai`), and target_mb.named_conv (every target's named conversions: num_cast etc. read a borrow's place).
- Masked bug found after that (panic "a composite part read before its binding adopts its slot"): inarybay's
  header_name_write returns `(v.at(0), rest)` = {ref u8, owned vec(u8)}; binding it -> h_bind_parts -> lborrow.bind
  `copied` branch derefs the part's ls_slot. Fix: lborrow bind copies only when the reference is not itself stored
  (`is_place` of lb_ptr_t on cv; llvm `_lv_place` now answers ls_slot with its ptr). A stored part binds as pointer.
- Debug trick: logs of the root export phase are lost on panic; make the suspect host fn `fail_err(loc, "DBG ...")`
  instead (h_ssa / h_bind_parts have `loc`): the error carries the site chain (source/expr ids). Source 576 =
  inarybay-llvm.atz, 10 = lifetimes.atz in http-test builds.
- http-test now BUILDS; runtime: parsed method/header names carry 1-2 trailing garbage bytes ("POST\xabd",
  "Host\x06") -> investigating (log .work/tmp/b5/t1.log).
