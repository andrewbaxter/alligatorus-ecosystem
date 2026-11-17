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
- tests/model: 70/70 pass with step 1 (.work/tmp/b5/t2.log).

## Step 2: level references `L<i>` (lat) as pointers (done)
- lifetimes.py `_lat`: dispatch = own keys (+ under_id) / operators -> under's / rep keys -> addr_i rep (pointer) /
  none; cast_to under derefs (lb_deref_m); fields read the deref'd place (delegate_field read=); bind/initial_bind
  over lb_ptr_t(under); temp drop drops the pointer; answers under_i. luref -> lat = lb_addr_m (owner's address);
  destructor oref -> lat = lb_addr_er of the (converted) place.
- borrow_ref_test.py check 8: lifetimes.own record, `ol = o as L0`, `ol.n = 6`, owner sees 6. Verified: status 8
  without the lat change, passes with it.
- Core run after step 2 (.work/tmp/b5/c1.log): memory + collections + llvm + http non-wasm: 102 tests, only
  http-test fails (runtime garbage bytes in parsed names, see step 1).

## Step 3: remaining suites (in progress)
- batch A: uv sqlite net postgres ormning json* synth matrix-llvm -> .work/tmp/b5/r1.log; batch B: jiff non-wasm.
- NOTE zsh does not split $F: run lists via `bash -c 'F=$(ls ...); at test $F'`.
- http-test runtime ROOT CAUSE: the test app's snprintf (variadic host import) got `req.method.len` (a derived
  `ref i32`) as the borrow's POINTER (boundary_arg only converted borrows answering plain_i, i.e. owned ones).
  Fix: target_mb.boundary_arg reads any other reference through its place (read_ref). http-test PASSES (t4.log).
- batch A: 294 tests, 0 failed (.work/tmp/b5/r1.log)
- jiff non-wasm: 265 tests, 0 failed (r2.log). --check: only wat-2.0/webidl-wasm stale (boundary_arg) -> regenerated.
- FINAL: memory+collections+llvm+http+model non-wasm 172/172 (f1.log); batch A 294/294; jiff non-wasm 265/265;
  `python3 -m builders` clean, `--check` rc=0. wasm suites not run (expected failures on this branch).
