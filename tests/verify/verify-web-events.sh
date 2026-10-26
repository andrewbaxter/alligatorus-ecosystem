#!/usr/bin/env sh
# Builds webidl-events-test.atz to a directory and runs it in headless chromium (tests/verify/browser.mjs): a pen
# pointerdown with pressure 0.75, tiltX 30 and three coalesced events must reach the wasm listener as a PointerEvent
# handle (canvas 750x130 with the pressure read back from its text, data-p "0.75", body tabIndex 3), and a keydown's `key` must come back through string_len/string_copy.
# Usage: ecosystem/tests/verify/verify-web-events.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node,
# wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/web/webidl-events-test.atz" --dir "$W" >/dev/null 2>&1
cat > "$W/events.json" <<'JSON'
[{"eval": "(() => { const c = [0.1, 0.2, 0.3].map(p => new PointerEvent('pointermove', {pressure: p})); document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'pen', pressure: 0.75, tiltX: 30, coalescedEvents: c})); return true; })()"},
 {"eval": "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Ä', bubbles: true}))"},
 {"wait": 100}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --wait 1500 --events "$W/events.json" --expr '[document.querySelector("canvas").width, document.querySelector("canvas").height, document.body.tabIndex, document.body.getAttribute("data-key"), document.body.getAttribute("data-p")].join(" ")' | grep '^result: ')"
rm -rf "$W"
if [ "$got" != 'result: "750 130 3 Ä 0.75"' ]; then
    echo "FAIL webidl-events-test: '$got'"; exit 1
fi
echo "ok: webidl-events-test read the pointer event, its coalesced events and the key"
echo "ALL PASS"
