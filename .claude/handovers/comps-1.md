# comps-1 handover (editor components WAT -> llvm wasm32-browser)

## Log
- step 1 DONE (if place/temporary merge). Root cause: not the llvm `if` hook. The compiler (ConstEval `if`) types
  the `if` by its FIRST valued arm and converts every later arm to that type (Eval.typecheckConvert). On llvm,
  `vec.at(i)` reached from a root is a borrow (lifetimes `lb`, a pointer to the element place: borrows.py "any
  other runtime place reached from a root"); the else arm `0.0` (a temporary f64) then converts to that borrow
  through the borrow's castFrom of a plain under value, which took `addr` of a temporary -> "llvm: a temporary f64
  is not a place". (Reverse order always worked: borrow -> under reads.) Fix: values.atz `addr_i` gained
  `spill({xx, loc, cv}) -> eresult(cve)` (the temporary stored at a fresh place of its own: llvm = `mod.slot` +
  store, result `_lval_mem`); borrows.py castFrom of a plain under value spills a runtime non-place first
  (only there; `addr` stays strict for every other caller); elem-view delegates `spill`. Regression: vec-test
  (if element/temporary both orders, both arms). vector_spline prev_or_zero reverted to `k.if_else(...)`.
  collections/llvm/memory: 131 tests, 15 fail = the known WAT borrow fails (port-1 list).
- step 2 DONE: webgl-uniforms.atz is llvm only (`llvm_fn {mod, name, fields}`: h_layout via mod.m().xx(), block =
  `llvm.h_alloc_dep {name, ty: llvm.h_array{elem: u32, count: size/4}}`; `_block_ptr` calls the dep value for the
  address, `ptr` field = that address; `_place` ptr_casts it). Its only user web_wiggle ported to llvm
  wasm32-browser (Kit, closure-llvm frame closure bound then `.forget()`, cells = k.global_ array(i32,3) read back
  `as handle.raw`, getContext result adopted `as i32 as gl_h.own`). tests/web/web-wiggle.att now builds files +
  web-wiggle.sh (chromium readPixels: centre 0, corner 127/128) PASS. NOTE: editor_canvas does NOT use
  webgl-uniforms (plain uniform4f/1f/1i).
- step 3 DONE: editor_canvas, editor_canvas_test, editor_layers, editor_layers_test ported with .claude/port.py
  (mechanical renames, see its SUBS: dcall->call, ifelse->if_else, elem->at, band/bor, sempty, k.some("x", v) ->
  k.call("x_some", v), k.none("x") -> k.call("x_none") (also multi-line), wasm->llvm bindings/files, closure/iface
  FILES[LLVM], math_wasm->math_llvm) plus by hand: canvas imports libc (k.floor/...), drops its own t_pu8 (Kit
  binds it), `from ..target_mb import LLVM`; canvas test pixels = `llvm.data_dep {name, elem: t_u8, values:
  list_new(int, ...)}` used as `k.gptr("pixels")`. editor_canvas_shaders unchanged (glsl only). Registry: editor-canvas,
  editor-canvas-test, editor-layers back. tests/editor/editor-canvas-test.att + editor-layers-test.att PASS (chromium).

- step 4 DONE: full regen + `python3 -m builders --check` rc=0. Suite tests/editor tests/web tests/wasm32
  tests/merman + vec-test-err-cast: 30 tests, 4 fail, all expected: calligraphy, merman stylus-recorder (unported
  components), merman editor-hello-test (WAT), web/webidl-events-test (WAT, port-1 list). Squashed into 3 commits
  on `comps` (base 1d961d9).

## For the next agent (ports: editor_record, editor_smooth, editor_spline, editor_raster, calligraphy, merman)
- Tooling: `python3 .claude/port.py builders/editor/<f>.py ...` does the mechanical renames and lists remaining
  `wasm` lines; then add `from ..target_mb import LLVM` if FILES[LLVM] got used, import libc
  (`e.let("libc", e.import_local("libc", "libc-2.42.atz"))`) when k.floor/ceil/sqrt/fabs/fmin/fmax are used (the
  build error is "No bound value with id [Str[value=libc]"), drop own `t_pu8`/`t_pv` bindings (Kit.bind makes them).
  Single-module compile check: `at-comps build code/editor/<f>.atz | grep -o '"expr":[0-9]*,"messages":\[[^]]*\]'`;
  map expr ids with `zstd -d -q -c code/... | python3 /mnt/home-dev/r/alligs/allig3/.work/tmp/port/findid.py ID`.
  App-based test modules take >120 s to build the first time: run them in the background (cache after).
- What the survey found (not yet ported, mechanical except where noted):
  * editor_record: dcall/ifelse; no address code. Registry entry `("editor-record.atz", "editor_record", ())`
    removed in edbase: re-add after "editor-layers.atz" (old order: layers, layers-test, record, smooth, spline,
    raster, calligraphy).
  * editor_smooth: `wasm.record` only. editor_spline: 3x `wasm.record`. editor_raster: `wasm.record`, `wasm.unit`
    (llvm has `llvm.unit` too).
  * calligraphy, merman stylus_recorder: App users (app.py already llvm); need canvas/record/smooth/spline/raster
    ported first. calligraphy.att/.sh in tests/editor, stylus-recorder.att/.sh in tests/merman.
  * merman: editor-hello-test.atz (builders/merman/editor_hello_test.py) is still the WAT raw-protocol test over
    merman-editor.atz (WAT); editor-hello-test-llvm.atz already exists (merman_editor FILE_LLVM). Porting = make
    the llvm one the only one (delete the WAT test + merman-editor.atz entry if nothing else uses it) - check
    `grep -rn merman-editor.atz builders tests`.
- Known-red baseline (not caused here): collections/memory `*-wasm` tests (WAT borrow fails, port-1 list): closure,
  hashmap, idmap, iface-tagged, orec, owned, record, union -wasm; memory borrow-ref, box, box-trap-rw/wr/ww,
  leveled, loans -wasm.
