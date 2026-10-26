#!/usr/bin/env sh
# Builds editor-layers-test.atz and runs it in the editor host page (tests/verify/editor-host.html) in headless chromium:
# the list shows its layers in order with the first selected; a row's checkbox writes the layer's entry as an undo
# level; clicking a row selects it; moving and removing layers reorder the rows and keep the selection; undo takes the
# entry back out and the row follows (removing a layer without an entry changes nothing: no level); adding and
# removing a layer fifty times leaves no WebIDL handle behind.
# Usage: ecosystem/tests/verify/verify-editor-layers.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node,
# wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
python3 -I "$E/tests/verify/editor-files.py" "$E/code/editor/editor-layers-test.atz" "$W"
cp "$E/tests/verify/editor-host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "window.names = () => [...document.querySelectorAll('.ed_layer_name')].map(n => n.textContent).join(','); window.sel = () => [...document.querySelectorAll('.ed_layer')].map(r => r.classList.contains('ed_layer_selected') ? 1 : 0).join(''); [host.started, host.errors.length, host.docText(), names(), sel()].join('|')"},
 {"eval": "(() => { const c = document.querySelector('.ed_layer input[type=checkbox]'); c.checked = false; c.dispatchEvent(new Event('change')); return host.docText(); })()"},
 {"eval": "document.querySelectorAll('.ed_layer')[2].click(); sel()"},
 {"eval": "document.querySelectorAll('button')[0].click(); [names(), sel()].join('|')"},
 {"eval": "document.querySelectorAll('button')[1].click(); [names(), sel()].join('|')"},
 {"eval": "host.levels.length"},
 {"eval": "host.undo(); [host.docText(), document.querySelectorAll('.ed_layer input[type=checkbox]')[1].checked].join('|')"},
 {"eval": "document.querySelectorAll('button')[2].click(); [names(), host.logs.join()].join('|')"},
 {"eval": "host.errors.length"}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --page editor-host.html --wait 1500 --events "$W/events.json")"
rm -rf "$W"
want='eval: "true|0||A,B,C|100"
eval: "{\"layers\":{\"1\":{\"v\":0,\"o\":1}}}"
eval: "001"
eval: "C,A,B|100"
eval: "C,A|10"
eval: 1
eval: "{\"layers\":{}}|true"
eval: "C,A|0"
eval: 0'
if [ "$got" != "$want" ]; then
    echo "FAIL editor-layers-test: '$got'"; exit 1
fi
echo "ok: editor-layers-test lists, selects, moves and removes layers; a row's visibility is an undo level"
echo "ALL PASS"
