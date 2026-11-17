#!/usr/bin/env sh
# Builds webidl-events-test-closure-llvm.atz (the llvm target, wasm32-browser) to a directory and runs it in headless chromium (tests/tools/browser.mjs): a pen
# pointerdown with pressure 0.75, tiltX 30 and three coalesced events must reach the wasm listener (a closure) as a PointerEvent
# handle (canvas 750x130 with the pressure read back from its text, data-p "0.75" and data-q "1.75" through the
# hook's argument tuple, body tabIndex 3), and a keydown's `key` must come back through string_len/string_copy.
# Usage: the check of webidl-events-test-closure-llvm.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cat > "$W/events.json" <<'JSON'
[{"eval": "(() => { const c = [0.1, 0.2, 0.3].map(p => new PointerEvent('pointermove', {pressure: p})); document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'pen', pressure: 0.75, tiltX: 30, coalescedEvents: c})); return true; })()"},
 {"eval": "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Ä', bubbles: true}))"},
 {"until": "document.body.getAttribute('data-key') !== null && document.body.getAttribute('data-p') !== null"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --until 'document.querySelector("canvas") !== null' --events "$W/events.json" --expr '[document.querySelector("canvas").width, document.querySelector("canvas").height, document.body.tabIndex, document.body.getAttribute("data-key"), document.body.getAttribute("data-p"), document.body.getAttribute("data-q")].join(" ")' | grep '^result: ')"
if [ "$got" != 'result: "750 130 3 Ä 0.75 1.75"' ]; then
    echo "FAIL webidl-events-test-closure-llvm: '$got'"; exit 1
fi
if ! node "../tools/mapcheck.mjs" "$W" --wasm; then echo "FAIL webidl-events-test-closure-llvm wasm map check"; exit 1; fi
echo "ok: webidl-events-test-closure-llvm read the pointer event, its coalesced events and the key"
echo "ALL PASS"
