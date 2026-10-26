#!/usr/bin/env sh
# Builds editor-ui-test.atz and runs it in the editor host page (tests/verify/editor-host.html) in headless chromium: each
# control's event must write its value into the document as one undo level, undo must take them back out, and a
# document present at start must show in the controls.
# Usage: ecosystem/tests/verify/verify-editor-ui.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node,
# wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
python3 -I "$E/tests/verify/editor-files.py" "$E/code/editor/editor-ui-test.atz" "$W"
cp "$E/tests/verify/editor-host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, host.docText(), document.querySelectorAll('.ed_side .ed_row').length].join('|')"},
 {"eval": "document.querySelector('button').click(); document.querySelector('button').click(); host.docText()"},
 {"eval": "(() => { const r = document.querySelector('input[type=range]'); r.value = '7.5'; r.dispatchEvent(new Event('input')); const s = document.querySelector('select'); s.selectedIndex = 1; s.dispatchEvent(new Event('change')); const c = document.querySelector('input[type=checkbox]'); c.checked = true; c.dispatchEvent(new Event('change')); const t = document.querySelector('input[type=text]'); t.value = 'a\"b'; t.dispatchEvent(new Event('change')); return host.docText(); })()"},
 {"eval": "host.levels.length"},
 {"eval": "host.undo(); host.undo(); host.undo(); host.docText()"},
 {"eval": "host.redo(); host.docText()"},
 {"eval": "host.errors.length"}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --page editor-host.html --wait 1500 --events "$W/events.json")"
want='eval: "true|0||4"
eval: "{\"t\":{\"1\":2}}"
eval: "{\"t\":{\"1\":2,\"2\":7.5,\"3\":1,\"4\":1,\"5\":\"a\\\"b\"}}"
eval: 6
eval: "{\"t\":{\"1\":2,\"2\":7.5}}"
eval: "{\"t\":{\"1\":2,\"2\":7.5,\"3\":1}}"
eval: 0'
if [ "$got" != "$want" ]; then
    rm -rf "$W"; echo "FAIL editor-ui-test events: '$got'"; exit 1
fi
cat > "$W/load.json" <<'JSON'
[{"eval": "[host.errors.length, document.querySelector('input[type=range]').value, document.querySelector('select').selectedIndex, document.querySelector('input[type=checkbox]').checked].join('|')"}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --page 'editor-host.html?name=editor-ui-test.json&doc=%7B%22t%22%3A%7B%222%22%3A4%2C%223%22%3A1%2C%224%22%3A1%7D%7D' --wait 1500 --events "$W/load.json")"
rm -rf "$W"
if [ "$got" != 'eval: "0|4|1|true"' ]; then
    echo "FAIL editor-ui-test load: '$got'"; exit 1
fi
echo "ok: editor-ui-test controls write the document, undo and redo, and show a loaded document"
echo "ALL PASS"
