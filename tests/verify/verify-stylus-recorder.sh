#!/usr/bin/env sh
# Builds stylus-recorder.atz and runs it in the editor host page (tests/verify/editor-host.html) in headless chromium: two
# pen strokes are recorded (two undo levels, two entries of the document's `strokes` section, each with its samples
# and twelve fields), undo and redo remove and restore the second, the clear button removes both (a third level),
# the fit button and stop run without errors.
# Usage: ecosystem/tests/verify/verify-stylus-recorder.sh   (the compiler is `at` on PATH, or the one `AT` names; needs
# node, wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
python3 -I "$E/tests/verify/editor-files.py" "$E/code/merman/stylus-recorder.atz" "$W"
cp "$E/tests/verify/editor-host.html" "$W/"
cat > "$W/extra.json" <<'JSON'
[{"wait": 500},
 {"eval": "(() => { const d = JSON.parse(host.docText()); const s = d.strokes['1'].s; return [host.errors.length, host.levels.length, Object.keys(d.strokes).join(), s.length, s[0].length, s[10][3] > 0.2 && s[10][3] <= 1, s[10][4]].join('|'); })()"},
 {"eval": "host.undo()"},
 {"eval": "Object.keys(JSON.parse(host.docText()).strokes).join()"},
 {"eval": "host.redo()"},
 {"eval": "Object.keys(JSON.parse(host.docText()).strokes).join()"},
 {"eval": "document.querySelectorAll('.ed_button')[1].click(); true"},
 {"wait": 200},
 {"eval": "document.querySelector('.ed_side .ed_button').click(); true"},
 {"wait": 200},
 {"eval": "[host.levels.length, Object.keys(JSON.parse(host.docText()).strokes).length].join('|')"},
 {"eval": "host.stop()"},
 {"eval": "host.errors.length"}]
JSON
python3 -I "$E/tests/verify/editor-strokes.py" "$W/events.json" "$W/extra.json"
got="$(node "$E/tests/verify/browser.mjs" "$W" --page editor-host.html --wait 2500 --events "$W/events.json" | tr '\n' ' ')"
rm -rf "$W"
want='eval: "0|2|1,2|41|12|true|20" eval: true eval: "1" eval: true eval: "1,2" eval: true eval: true eval: "3|0" eval: undefined eval: 0 '
if [ "$got" != "$want" ]; then
    echo "FAIL stylus-recorder: '$got'"; exit 1
fi
echo "ok: stylus-recorder records strokes with their fields, undoes, redoes, clears, fits and stops"
echo "ALL PASS"
