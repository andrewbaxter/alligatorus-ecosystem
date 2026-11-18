# comps-2 handover (remaining editor components + apps WAT -> llvm wasm32-browser)

## Log
- step 1 DONE: editor_record: port.py + libc import (fmin/fmax); registry after editor-layers-test; compiles.
- step 2 DONE: editor_smooth: port.py + LLVM import; compiles.
- step 3 DONE: editor_spline, editor_raster: port.py + LLVM + libc imports; raster text_wasm -> text_llvm (same
  int_text API). Both compile (libraries; llvm IR only comes with an app build).
- step 4: merman: merman_editor.py is llvm only (FILE = "merman-editor-llvm.atz", module(e) no kind; app.py and
  editor_hello_test_llvm import FILE). WAT editor_hello_test.py + its .att/.sh + code/merman/{editor-hello-test,
  merman-editor}.atz deleted (the llvm hello test is the same protocol test plus a wasm map check).
- step 5 DONE: calligraphy.py/stylus_recorder.py needed no changes (App already llvm); calligraphy.att PASS (198 s first build).
- step 6 DONE: full regen (no changes) + `--check` rc=0. Suite tests/editor tests/merman tests/web tests/wasm32:
  28 tests, 1 fail = web/webidl-events-test (WAT, port-1 list). stylus-recorder, editor-hello-test-llvm PASS.
  No llvm target fixes were needed.
