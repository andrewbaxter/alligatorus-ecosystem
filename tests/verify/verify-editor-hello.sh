#!/usr/bin/env sh
# Builds editor-hello-test.atz, extracts its files as merman reads them (tests/verify/editor-files.py) and runs it in the
# editor host page (tests/verify/editor-host.html, a stand-in for merman's pane) in headless chromium: the empty document
# must become "edited" (one undo level, written to out.txt), undo and redo must swap it, and stop must run.
# Usage: ecosystem/tests/verify/verify-editor-hello.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node,
# wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
python3 -I "$E/tests/verify/editor-files.py" "$E/code/merman/editor-hello-test.atz" "$W"
cp "$E/tests/verify/editor-host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelector('p').textContent, host.docText(), host.levels.length, Object.keys(host.files).join(), host.logs.join()].join('|')"},
 {"eval": "host.undo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.redo()"},
 {"eval": "[document.querySelector('p').textContent, host.docText()].join('|')"},
 {"eval": "host.stop()"},
 {"eval": "[document.querySelector('p').textContent, host.errors.length].join('|')"}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --page editor-host.html --wait 1500 --events "$W/events.json" | tr '\n' ' ')"
rm -rf "$W"
want='eval: "true|0|edited|edited|1|out.txt|fs done" eval: true eval: "|" eval: true eval: "edited|edited" eval: undefined eval: "stopped|0" '
if [ "$got" != "$want" ]; then
    echo "FAIL editor-hello-test: '$got'"; exit 1
fi
echo "ok: editor-hello-test ran on the editor protocol (doc, undo, redo, fs, stop)"
echo "ALL PASS"
