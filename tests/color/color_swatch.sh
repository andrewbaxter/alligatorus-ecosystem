#!/usr/bin/env sh
# Builds color_swatch.atz (the llvm target, wasm32-browser), the merman node plugin for `color.srgb {...}` calls, checks
# the declaration merman registers it by (editor name, node hook type name), and runs it in the editor host page
# (tests/tools/editor_host.html, a stand-in for merman's pane) in headless chromium on the node protocol: the call
# node of color_test.atz (all four channels number literals) shows a swatch whose background is the channels as
# written and a color input at their rgb hex; a picked color hands back the node with red/green/blue rewritten
# (hex/255) and every id and every other value kept, and repaints the swatch; a node whose alpha is not a number
# literal empties the root and the first node brings the swatch back; stop leaves no heap block live
# (`heap_live()`, the test platform layer's, platform_browser_heap_check.atz). The module must import from its hosts
# alone (the browser's `webidl`, merman's `merman`; tests/tools/wasm_imports.mjs).
# Usage: the check of color_swatch.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
if [ "$(cat "$W/editor_name")" != "Color" ] || [ "$(cat "$W/hook_type_0")" != "color" ]; then
    echo "FAIL color_swatch declaration: '$(cat "$W/editor_name")' '$(cat "$W/hook_type_0")'"; exit 1
fi
if ! node "../tools/wasm_imports.mjs" "$W/main.wasm" webidl merman; then
    echo "FAIL color_swatch imports beyond its hosts"; exit 1
fi
cp "../tools/editor_host.html" "$W/"
# the call node of color_test.atz as merman hands it over (`color.srgb {red: 1.0, green: 0.5, blue: 0.25, alpha: 1.0}`)
cat > "$W/node.json" <<'JSON'
{"id":17,"variant":{"call":{"func":{"id":18,"variant":{"field":{"base":{"id":20,"variant":{"scope_use":{"id":21,"variant":{"literal":{"str":"color"}}}}},"key":{"id":19,"variant":{"literal":{"str":"srgb"}}}}}},"arg":{"id":22,"variant":{"record":[{"key":{"id":23,"variant":{"literal":{"str":"red"}}},"value":{"id":24,"variant":{"literal":{"number":1.0}}}},{"key":{"id":25,"variant":{"literal":{"str":"green"}}},"value":{"id":26,"variant":{"literal":{"number":0.5}}}},{"key":{"id":27,"variant":{"literal":{"str":"blue"}}},"value":{"id":28,"variant":{"literal":{"number":0.25}}}},{"key":{"id":29,"variant":{"literal":{"str":"alpha"}}},"value":{"id":30,"variant":{"literal":{"number":1.0}}}}]}}}}}
JSON
# the same call with alpha bound to a name instead of a number literal
cat > "$W/node_named.json" <<'JSON'
{"id":17,"variant":{"call":{"func":{"id":18,"variant":{"field":{"base":{"id":20,"variant":{"scope_use":{"id":21,"variant":{"literal":{"str":"color"}}}}},"key":{"id":19,"variant":{"literal":{"str":"srgb"}}}}}},"arg":{"id":22,"variant":{"record":[{"key":{"id":23,"variant":{"literal":{"str":"red"}}},"value":{"id":24,"variant":{"literal":{"number":1.0}}}},{"key":{"id":25,"variant":{"literal":{"str":"green"}}},"value":{"id":26,"variant":{"literal":{"number":0.5}}}},{"key":{"id":27,"variant":{"literal":{"str":"blue"}}},"value":{"id":28,"variant":{"literal":{"number":0.25}}}},{"key":{"id":29,"variant":{"literal":{"str":"alpha"}}},"value":{"id":30,"variant":{"scope_use":{"id":31,"variant":{"literal":{"str":"opacity"}}}}}}]}}}}}
JSON
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelector('#root div div').style.background, document.querySelector('#root input').type, document.querySelector('#root input').value, host.levels.length].join('|')"},
 {"eval": "(() => { const i = document.querySelector('#root input'); i.value = '#336699'; i.dispatchEvent(new Event('input')); return host.levels.length; })()"},
 {"until": "host.idle()"},
 {"eval": "fetch('node.json').then((r) => r.json()).then((d) => { const e = d.variant.call.arg.variant.record; e[0].value.variant.literal.number = 0.2; e[1].value.variant.literal.number = 0.4; e[2].value.variant.literal.number = 0.6; return JSON.stringify(JSON.parse(host.docText())) === JSON.stringify(d); })"},
 {"eval": "[document.querySelector('#root div div').style.background, document.querySelector('#root input').value, host.errors.length].join('|')"},
 {"eval": "fetch('node_named.json').then((r) => r.text()).then((t) => { host.outside(t); return document.getElementById('root').childNodes.length; })"},
 {"eval": "fetch('node.json').then((r) => r.text()).then((t) => { host.outside(t); return [document.getElementById('root').childNodes.length, document.querySelector('#root input').value].join('|'); })"},
 {"eval": "host.stop()"},
 {"eval": "host.errors.length"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page 'editor_host.html?name=node&docfile=node.json' --until 'host.idle()' --events "$W/events.json" | tr '\n' ' ')"
want='eval: "true|0|color(srgb 1 0.5 0.25)|color|#ff8040|0" eval: 1 eval: true eval: "color(srgb 0.2 0.4 0.6)|#336699|0" eval: 0 eval: "1|#ff8040" eval: 0 eval: 0 '
if [ "$got" != "$want" ]; then
    echo "FAIL color_swatch: '$got'"; exit 1
fi
if ! node "../tools/map_check.mjs" "$W" --wasm; then echo "FAIL color_swatch wasm map check"; exit 1; fi
echo "ok: color_swatch shows the channels, writes a picked color back into the node's literals and stops"
echo "ALL PASS"
