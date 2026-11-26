#!/usr/bin/env sh
# Builds editor-hello-test.atz (the llvm target, wasm32-browser), checks the declaration merman registers the editor by
# (name, input extension), extracts its files as merman reads them (tests/tools/editor-files.py) and runs it in the
# editor host page (tests/tools/editor-host.html, a stand-in for merman's pane) in headless chromium: the empty document
# must become "edited" (one undo level, written to out.txt), undo and redo must swap it, and stop must run and leave no
# heap block live (`heap_live()`, the test platform layer's, platform-browser-heapcheck.atz). The module
# must import from its hosts alone (the browser's `webidl`, merman's `merman`; tests/tools/wasm-imports.mjs).
# Usage: the check of editor-hello-test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
# the editor's declaration, read from the export as merman registers it
if [ "$(cat "$W/editor-name")" != "Hello" ] || [ "$(cat "$W/editor-input-0")" != "txt" ]; then
    echo "FAIL editor-hello-test declaration: '$(cat "$W/editor-name")' '$(cat "$W/editor-input-0")'"; exit 1
fi
if ! node "../tools/wasm-imports.mjs" "$W/main.wasm" webidl merman; then
    echo "FAIL editor-hello-test imports beyond its hosts"; exit 1
fi
cp "../tools/editor-host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelector('p').textContent, host.docText(), host.levels.length, Object.keys(host.files).join(), host.logs.join()].join('|')"},
 {"eval": "host.undo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.redo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.stop()"},
 {"eval": "[document.querySelector('p').textContent, host.errors.length].join('|')"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page editor-host.html --until 'host.idle()' --events "$W/events.json" | tr '\n' ' ')"
want='eval: "true|0|edited|edited|1|out.txt|fs done" eval: true eval: "|" eval: true eval: "edited|edited" eval: 0 eval: "stopped|0" '
if [ "$got" != "$want" ]; then
    echo "FAIL editor-hello-test: '$got'"; exit 1
fi
if ! node "../tools/mapcheck.mjs" "$W" --wasm; then echo "FAIL editor-hello-test wasm map check"; exit 1; fi
echo "ok: editor-hello-test ran on the editor protocol (doc, undo, redo, fs, stop)"
echo "ALL PASS"
