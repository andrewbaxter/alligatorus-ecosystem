#!/usr/bin/env sh
# Builds hello-web-llvm.atz (hello-web on the llvm target, wasm32-browser) to a directory and runs its main.js under node with a stub DOM (tests/tools/web-stub.mjs): the
# <h1> must be appended with its text, and the five owned handles (window, document, h1, body, and the handle
# appendChild returns, dropped as an unused result) must be released, and no heap block may be live after the run (the
# test platform layer's `heap_live()`, platform-browser-heapcheck.atz). Both debug maps (main.js.map, main.wasm.map)
# must check against their frame sidecars (tests/tools/mapcheck.mjs), and the module must import from the browser host
# alone (`webidl`; tests/tools/wasm-imports.mjs): its C runtime is in it (crt-browser.atz). Each import has exactly
# one glue function in main.js (tests/tools/wasm-glue.mjs: the render names each import's metadata once).
# Usage: the check of hello-web-llvm.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
if ! node "../tools/wasm-imports.mjs" "$W/main.wasm" webidl; then
    echo "FAIL hello-web-llvm imports beyond the host"; exit 1
fi
if ! node "../tools/wasm-glue.mjs" "$W" webidl; then
    echo "FAIL hello-web-llvm glue does not match the imports"; exit 1
fi
got="$(node "../tools/web-stub.mjs" "$W")"
if ! node "../tools/mapcheck.mjs" "$W" || ! node "../tools/mapcheck.mjs" "$W" --wasm; then
    echo "FAIL hello-web-llvm map check"; exit 1
fi
if [ "$got" != "h1:Hello world released:5 heap:0" ]; then
    echo "FAIL hello-web-llvm stub run: '$got'"; exit 1
fi
echo "ok: hello-web-llvm appended h1 and released 5 handles, no heap block live"
echo "ALL PASS"
