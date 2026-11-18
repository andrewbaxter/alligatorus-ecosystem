# jiffw-1 handover (WAT -> llvm-wasm32, non-editor)
## Design decisions
- llvm_config: new constant `os` ("linux" x86_64, "wasi" wasm32/wasm32-browser); jiff's now layer selects per-os
  bodies by `mb.field(rec{linux: stage, wasi: stage}, lib.config.os)` (now_native.bodies).
- jiff wasi semantics = Rust jiff on wasm32-wasip1: clock = WASI clock_time_get (wasi-libc clockid_t is a pointer),
  getenv for TZ, no zone default, no readlink, libc open/read with wasi-libc O_RDONLY=0x04000000, EINTR=27.
- jiff kits: dynamic/llvm/js (WAT kit deleted; `environ` env variant + system_environ_tz deleted). Test targets:
  dynamic/llvm/wasm32/js (table.KIT_OF_TARGET wasm32->llvm; roots = config_select + llvm root).
- jiff-now-expected.json: key "wasm" renamed "wasm32" (same rules; no oracle rerun).
## Steps
- step 1 (in progress): subagent stripped WAT branches from 10 collections/memory test builders (byte-identical llvm).
  registry/port.py updated; 12 new wasm32 ports + atts; WAT atts/atz removed. jiff refactor done, regenerating.
- subagent #2: random_test_wasm/idmap_test strip, text/float_test_wasm deletion, leveled_test llvm port.
- subagent #2 done: random_test_wasm/idmap_test llvm-only (module(e)), text/float_test_wasm.py deleted (data moved), byte-identical.
- webidl-events-test (WAT) deleted: covered by webidl-events-test-closure-llvm (same checks); lists inlined into webidl_events_test_llvm.py.
- leveled_test llvm port BLOCKED (design): record-llvm stores an L0 field with `set`, L0 (lifetimes _lat) has no AspectSet on llvm.
  Patch parked at .work/tmp/strip/leveled-llvm.patch. leveled-test-wasm (+err-drop/-level, WAT) left as is (WAT test fails).
- jiff wasm32 roots generated (88). Testing int128-1 + now (llvm, wasm32).
- jiff-core-now.atz must be regenerated after now.py changes (was stale: map.get f_system_environ_tz). Regenerated.
- roots/now_roots: target `lib` now taken from the setup level (k.lib), one instance with `m`. jiff-llvm-test-now PASSES (native).
- BLOCKER (compiler): jiff-wasm32 roots fail. First: "source object(llvm module) cannot convert to dest object(llvm module)"
  (root's top-level llvm-ir-22 import vs the lowered setup block's import = two instances under config_select;
  natively they are one). After the root fix: "reinterpret: value is not a object(llvm target)" at many sites in
  source 11 (likely jiff-llvm.atz, whose top-level and setup-level both import llvm-ir-22.atz) — the same
  duplicate-instance issue inside the kit. Idmap/box wasm32 ports work because all llvm use is in one level.
  Logs: .work/tmp/jiffw/t2.log; kept dirs /tmp/allig-test2693237678796842747, /tmp/allig-test14621099261882272624.
- NOT yet run: the 12 new collections/memory wasm32 tests, full regen, --check, suites, squash.
- t3: tests/wasm32 (22 incl. 12 new) + webidl-events llvm x2 + idmap/random/text/float llvm: 26/26 PASS. NEXT: resolve jiff wasm32 blocker; then full regen, --check, suites, squash.
