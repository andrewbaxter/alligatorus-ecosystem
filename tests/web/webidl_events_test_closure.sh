#!/usr/bin/env sh
# Builds webidl_events_test_closure.atz (the llvm target, wasm32-browser) to a directory and runs it in headless chromium (tests/tools/browser.mjs): a pen
# pointerdown with pressure 0.75, tiltX 30 and three coalesced events must reach the wasm listener (a closure) as a PointerEvent
# handle (canvas 750x130 with the pressure read back from its text, data-p "0.75" and data-q "1.75" through the
# hook's argument tuple, body tabIndex 3), a keydown's `key` must come back through string_len/string_copy, and a
# click on the listener whose handle was released must throw a JS Error (window `error` event) without running it
# (no data-click); the canvas cast to an HTMLInputElement (the checked downcast on the wrong interface) must yield none
# (data-cast "none"), and so must its borrow cast (data-cref "none"). The pointer and key listeners are typed (the
# event is a PointerEvent / KeyboardEvent by the spec's event data, no cast); the first coalesced event (any handle)
# is read through the borrow cast to a PointerEvent (its pressure 0.25 in data-c); a synthetic `pointerdown` that is a
# plain Event must throw a JS TypeError (window `error` event) before reaching wasm (data-p still unset: data-mismatch
# "typeerror"). Before and after the events the heap must hold the two kept listeners' closures alone (`heap_live()`
# 2, the test platform layer's, platform_browser_heap_check.atz: the page keeps them; every event's allocations are
# freed). A canvas's toBlob with a BlobCallback (`Blob? blob`, the nullable callback argument) must reach wasm with a Blob
# while the canvas has pixels (data-blob-some "some") and with null once its width is 0 (data-blob-none "none"); both
# callbacks are kept and capture nothing (no heap allocation).
# Usage: the check of webidl_events_test_closure.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cat > "$W/events.json" <<'JSON'
[{"eval": "window.heapStart = window.wasmInstances[0].exports.heap_live()"},
 {"eval": "(() => { let got = 'none'; const h = ev => { got = (ev.error instanceof TypeError && document.body.getAttribute('data-p') === null) ? 'typeerror' : 'other'; ev.preventDefault(); }; window.addEventListener('error', h); document.body.dispatchEvent(new Event('pointerdown', {bubbles: true})); window.removeEventListener('error', h); document.body.setAttribute('data-mismatch', got); return true; })()"},
 {"eval": "(() => { const c = [0.25, 0.5, 0.125].map(p => new PointerEvent('pointermove', {pressure: p})); document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'pen', pressure: 0.75, tiltX: 30, coalescedEvents: c})); return true; })()"},
 {"eval": "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Ä', bubbles: true}))"},
 {"until": "document.body.getAttribute('data-key') !== null && document.body.getAttribute('data-p') !== null && document.body.getAttribute('data-blob-some') !== null && document.body.getAttribute('data-blob-none') !== null"},
 {"eval": "(() => { let got = 'none'; const h = ev => { got = (ev.error instanceof Error && String(ev.error.message).includes('released')) ? 'error' : 'other'; ev.preventDefault(); }; window.addEventListener('error', h); document.body.dispatchEvent(new MouseEvent('click', {bubbles: true})); window.removeEventListener('error', h); document.body.setAttribute('data-released', got); return true; })()"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --until 'document.querySelector("canvas") !== null' --events "$W/events.json" --expr '[window.heapStart, window.wasmInstances[0].exports.heap_live(), document.querySelector("canvas").width, document.querySelector("canvas").height, document.body.tabIndex, document.body.getAttribute("data-key"), document.body.getAttribute("data-p"), document.body.getAttribute("data-q"), document.body.getAttribute("data-released"), String(document.body.getAttribute("data-click")), document.body.getAttribute("data-cast"), document.body.getAttribute("data-cref"), document.body.getAttribute("data-c"), document.body.getAttribute("data-mismatch"), document.body.getAttribute("data-blob-some"), document.body.getAttribute("data-blob-none")].join(" ")' | grep '^result: ')"
if [ "$got" != 'result: "2 2 750 130 3 Ä 0.75 1.75 error null none none 0.25 typeerror some none"' ]; then
    echo "FAIL webidl_events_test_closure: '$got'"; exit 1
fi
if ! node "../tools/map_check.mjs" "$W" --wasm; then echo "FAIL webidl_events_test_closure wasm map check"; exit 1; fi
echo "ok: webidl_events_test_closure read the pointer event, its coalesced events and the key; the released callback threw; the wrong downcasts failed; toBlob gave a Blob, then null; only the kept listeners stay on the heap"
echo "ALL PASS"
