# mema-1 handover (eco worktree .work/eco-mema, branch `mema`, from mem 48666a9a)

Wrapper `.work/bin/at-mema` (compfix compiler, cache .work/cache-mema). Regen helper (serial `python3 -m builders` on
matching files, cd's into eco-mema): `.work/tmp/mema/regen.sh SUBSTR... @project` (prints a harmless "dirty:" line).
Expr locator: `python3 .work/tmp/mema/exprpath.py code/X.atz EXPR_ID`. Lint: black 26.5.1 `-l 120`, ruff
`check --select E,F,W --line-length 120` (nix paths in the lead brief; zsh: put files in an array).
To see a build_fail test's error: copy its .att with `"mode": "run", "stdout": ""` (name it `<dir>/x-zz.att`), run, delete.

## Done (commits on mema)
1. a679faf2 record-llvm `take((r, key))` (record.type result only; record.owning has none: its drop hook would be
   skipped). Ctors in record.py: `rctor_take` (extra field `ot` = owned type; casts r to ot = move, retags to the
   handle, stages `labeled m { let __h = h; let __v = takef((__h, key)); rest((__h, key)); return_to m (__v.move() |
   __v) }` -- host if_else on the field's `drops`, stage results cast to types_expr), `rctor_takef` (field out:
   elem_take_fn for a dropping field, the place for plain), `rctor_rest` (`_drop_fields_loop` skipping key + free).
   `drop_parts` now shares `_drop_fields_loop`. Tests: record-test steps (take owned k: sibling dropped once at the
   take, k dropped with its binding; take plain n: both dropped; take from a temporary) -- verified a flipped count
   fails; `record-test-err-take-use` (build_fail: "use of a moved owned value" at the use, verified).
2. 412cb371 json-llvm writer `into(w) -> ctx` (dep `json_writer_<name>_into`, body `wrec_take((w, "ctx"))`;
   `_record_of` binds `take` too); docstrings fixed (`let b = w.ctx` claim gone). json_two uses `jw_into` + new err
   step `writer_into` (json-two-libc-err-writer-into.att, error is at the jw_null(wb) after into: "reference to owned
   record cannot convert to dest mut record", verified site). editor_json: `jw_bytes` dep removed, `jw_into` exported;
   editor_state st_serialize/st_commit, jp_value/jp_value_or_null, editor_json_test use it. Note: editor-json.atz /
   editor-state.atz have no x86 code file (only -wasm32 + tests are materialized).
   tests: json-two 7/7, editor-json-test ok, record-test + err ok.
3. ffa31e36 borrows.py h_wrap: the no-value early return now unreserves + ends loans. FINDING: the gap described in
   mem-5 does not reproduce: every union impl (option/union/tagged/json event/enum) yields a unit VALUE for a
   payload-less variant, which already reaches h_wrap's plain fallthrough (loans_end). Verified by sensitivity: with
   that fallthrough loans_end removed, the new loans-test step `match_arm` fails ("registered in gen 80"). New
   loans-test steps match_unit/match_some/match_else/match_else_some/match_arm (option of blocks, lifetime fn `ido`
   returning ob_mut). loans-test passes.

## Verified after these commits
Whole-tree regen wrote nothing; `python3 -m builders --check` exit 0. Groups (non-err .att only, --jobs 2):
collections+memory 36/36, json-echo+editor+merman+web 65/65, model+ormning+json-two 147/147. The `-err` build_fail
.att files could NOT be run as groups: the known compiler crash (ArrayIndexOutOfBounds -1 in
JavaBytecodeSequence.render, imports from cache) kills the whole runner (seen on orec-test-err-bwmv and
owned-test-err-temp); my new err tests passed when run alone (record-test-err-take-use, json-two-libc-err-writer-into).

## M5 (box declare/define) NOT STARTED -- design notes gathered
- box.py `_host` (lines ~238-344): layout-dependent = `elem_drops`, `off`, `bsum`, `bsize` + the bodies of m_elem /
  new_dep / free_dep (they `up(e, e.v("bsize"|"off"|"elem_drops"|"pelem"|"m_elem"), BODY_HOST)`); everything else
  (raw handle `bt` via `_raw_of` over FIELDS floor/elem/pv/pelem/m_elem, `owned_r` h_owning, shared clone/count,
  cell guards) is layout independent. Declared deps: `e.lower(e.fld(e.v("lib"), "h_func_declare"))` with
  `rec{name, params: list(str), ty}`; body later `lib.h_func_impl{dep, body}` (it THROWS misuse: themodel wraps it in
  `e.mb.try_catch_finally(..., ("__fe", errs_t(e), fail_errs(e, e.v("__fe"))), None)`, see themodel_llvm.py ~708).
- Failing host fns: `set_func(e, x, qual, name, arg_t, ret, body, fails=True, declare=...)`, failing style uses
  `Fail(lambda msg: fail_err(e, loc(e), msg), lambda errs: fail_errs(e, errs), True)` (themodel `_ff`),
  `floor_join(e, acc, typ, None)` = must_ok form. Const fn unwraps: `unwrap_m(e, hf_rec(e, "fn", ...), types_cve)`.
- Objects' fields are private to their methods: give `bdecl` accessor methods (target_mb `def_obj` + `accessor`, as
  record.py `rfield`), export its type (`bdecl: {type: t(bdecl)}`) so themodel's GRAPH_MAPS `boxes` can hold bdecls
  (themodel `_mb_t`/`_lmb_t` need a case for it); drop themodel `boxinfo` + `box_destroys`.
- themodel consumers to migrate: iby_llvm_check.py ~486 (`deref` via at(0)) /502 (tml.box), inarybay_llvm_gen.py
  ~1363/~1394, inarybay_llvm_nodes.py ~268/280, themodel_llvm_test.py (~92, ~230/248 `.at(0)` -> `.get()`), and
  memsys-3.md's list. Then remove ("model", "themodel_llvm") from registry SYS_IMPORTERS, regen @model + ormning +
  postgres, run model/ormning groups.

## Item 4 NOT STARTED
editor_canvas cv_tex_set/cv_tex_sub length-mismatch trap runtime test (commit 862c4767 added the trap); L13 test
(f8fe304b doc_ptr copy: host reads a stable copy after a later change).
