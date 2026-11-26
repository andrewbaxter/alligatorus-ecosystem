#!/usr/bin/env sh
# Builds hello_web.atz (hello_web on the llvm target, wasm32-browser) to a directory and runs its main.js under node with a stub DOM (tests/tools/web_stub.mjs): the
# <h1> must be appended with its text, and the five owned handles (window, document, h1, body, and the handle
# appendChild returns, dropped as an unused result) must be released, and no heap block may be live after the run (the
# test platform layer's `heap_live()`, platform_browser_heap_check.atz). Both debug maps (main.js.map, main.wasm.map)
# must check against their frame sidecars (tests/tools/map_check.mjs), and the module must import from the browser host
# alone (`webidl`; tests/tools/wasm_imports.mjs): its C runtime is in it (crt_browser.atz). Each import has exactly
# one glue function in main.js (tests/tools/wasm_glue.mjs: the render names each import's metadata once).
# Usage: the check of hello_web.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
if ! node "../tools/wasm_imports.mjs" "$W/main.wasm" webidl; then
    echo "FAIL hello_web imports beyond the host"; exit 1
fi
if ! node "../tools/wasm_glue.mjs" "$W" webidl; then
    echo "FAIL hello_web glue does not match the imports"; exit 1
fi
got="$(node "../tools/web_stub.mjs" "$W")"
if ! node "../tools/map_check.mjs" "$W" || ! node "../tools/map_check.mjs" "$W" --wasm; then
    echo "FAIL hello_web map check"; exit 1
fi
if [ "$got" != "h1:Hello world released:5 heap:0" ]; then
    echo "FAIL hello_web stub run: '$got'"; exit 1
fi
echo "ok: hello_web appended h1 and released 5 handles, no heap block live"
echo "ALL PASS"
