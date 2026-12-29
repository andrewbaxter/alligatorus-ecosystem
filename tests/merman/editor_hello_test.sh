#!/usr/bin/env sh
# Builds editor_hello_test.atz (the llvm target, wasm32-browser), a merman plugin with an input hook, checks the declaration merman
# registers it by (editor name, input hook extension), extracts its files as merman reads them (the test's `files` export) and runs it in the
# editor host page (tests/tools/editor_host.html, a stand-in for merman's pane) in headless chromium: the empty document
# must become "edited" (one undo level, written to out.txt), undo and redo must swap it, and stop must run and leave no
# heap block live (`heap_live()`, the test platform layer's, platform_browser_heap_check.atz). The module
# must import from its hosts alone (the browser's `webidl`, merman's `merman`; tests/tools/wasm_imports.mjs).
# Usage: the check of editor_hello_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
# the plugin's declaration, read from the export as merman registers it
if [ "$(cat "$W/editor_name")" != "Hello" ] || [ "$(cat "$W/hook_extension_0")" != "txt" ]; then
    echo "FAIL editor_hello_test declaration: '$(cat "$W/editor_name")' '$(cat "$W/hook_extension_0")'"; exit 1
fi
if ! node "../tools/wasm_imports.mjs" "$W/main.wasm" webidl merman; then
    echo "FAIL editor_hello_test imports beyond its hosts"; exit 1
fi
cp "../tools/editor_host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelector('p').textContent, host.docText(), host.levels.length, Object.keys(host.files).join(), host.logs.join()].join('|')"},
 {"eval": "host.undo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.redo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.stop()"},
 {"eval": "[document.querySelector('p').textContent, host.errors.length].join('|')"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page editor_host.html --until 'host.idle()' --events "$W/events.json" | tr '\n' ' ')"
want='eval: "true|0|edited|edited|1|out.txt|fs done" eval: true eval: "|" eval: true eval: "edited|edited" eval: 0 eval: "stopped|0" '
if [ "$got" != "$want" ]; then
    echo "FAIL editor_hello_test: '$got'"; exit 1
fi
if ! node "../tools/map_check.mjs" "$W" --wasm; then echo "FAIL editor_hello_test wasm map check"; exit 1; fi
echo "ok: editor_hello_test ran on the editor protocol (doc, undo, redo, fs, stop)"
echo "ALL PASS"
