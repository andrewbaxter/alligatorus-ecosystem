#!/usr/bin/env sh
# Builds editor_ui_test.atz and runs it in the editor host page (tests/tools/editor_host.html) in headless chromium: each
# control's event must write its value into the document as one undo level, undo must take them back out, and a
# document present at start must show in the controls. The document doc_ptr hands the host is a copy: it stays as it
# was when the store changes (an undo level applied) until the next doc_ptr. Stop leaves no heap block live
# (`heap_live()`, the test platform layer's, platform_browser_heap_check.atz).
# Usage: the check of editor_ui_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cp "../tools/editor_host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, host.docText(), document.querySelectorAll('.ed_side .ed_row').length].join('|')"},
 {"eval": "document.querySelector('button').click(); document.querySelector('button').click(); host.docText()"},
 {"eval": "(() => { const r = document.querySelector('input[type=range]'); r.value = '7.5'; r.dispatchEvent(new Event('input')); const s = document.querySelector('select'); s.selectedIndex = 1; s.dispatchEvent(new Event('change')); const c = document.querySelector('input[type=checkbox]'); c.checked = true; c.dispatchEvent(new Event('change')); const t = document.querySelector('input[type=text]'); t.value = 'a\"b'; t.dispatchEvent(new Event('change')); return host.docText(); })()"},
 {"eval": "host.levels.length"},
 {"eval": "host.undo(); host.undo(); host.undo(); host.docText()"},
 {"eval": "host.redo(); host.docText()"},
 {"eval": "(() => { const x = host.instance.exports; const m = () => new Uint8Array(x.memory.buffer); const d = new TextDecoder(); const p = x.doc_ptr(), n = x.doc_len(); const before = m().slice(p, p + n); host.pos--; const level = host.levels[host.pos]; const q = x.alloc(level.length); m().set(level, q); x.on_level(q, level.length, 0); const kept = d.decode(m().slice(p, p + n)); const p2 = x.doc_ptr(), n2 = x.doc_len(); host.docs[host.doc] = m().slice(p2, p2 + n2); return [d.decode(before), kept, host.docText()].join('|'); })()"},
 {"eval": "host.errors.length"},
 {"eval": "host.stop()"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page editor_host.html --until 'host.idle()' --events "$W/events.json")"
want='eval: "true|0||4"
eval: "{\"t\":{\"1\":2}}"
eval: "{\"t\":{\"1\":2,\"2\":7.5,\"3\":1,\"4\":true,\"5\":\"a\\\"b\"}}"
eval: 6
eval: "{\"t\":{\"1\":2,\"2\":7.5}}"
eval: "{\"t\":{\"1\":2,\"2\":7.5,\"3\":1}}"
eval: "{\"t\":{\"1\":2,\"2\":7.5,\"3\":1}}|{\"t\":{\"1\":2,\"2\":7.5,\"3\":1}}|{\"t\":{\"1\":2,\"2\":7.5}}"
eval: 0
eval: 0'
if [ "$got" != "$want" ]; then
    echo "FAIL editor_ui_test events: '$got'"; exit 1
fi
cat > "$W/load.json" <<'JSON'
[{"eval": "[host.errors.length, document.querySelector('input[type=range]').value, document.querySelector('select').selectedIndex, document.querySelector('input[type=checkbox]').checked].join('|')"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page 'editor_host.html?name=editor_ui_test.json&doc=%7B%22t%22%3A%7B%222%22%3A4%2C%223%22%3A1%2C%224%22%3Atrue%7D%7D' --until 'host.idle()' --events "$W/load.json")"
if [ "$got" != 'eval: "0|4|1|true"' ]; then
    echo "FAIL editor_ui_test load: '$got'"; exit 1
fi
echo "ok: editor_ui_test controls write the document, undo and redo, and show a loaded document"
echo "ALL PASS"
