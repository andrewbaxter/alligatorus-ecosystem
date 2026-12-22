#!/usr/bin/env sh
# Builds stylus_recorder.atz and runs it in the editor host page (tests/tools/editor_host.html) in headless chromium: two
# pen strokes are recorded (two undo levels, two entries of the document's `strokes` section, each with its samples
# and twelve fields), undo and redo remove and restore the second, the clear button removes both (a third level),
# the fit button and stop run without errors, and stop leaves no heap block live (`heap_live()`, the test platform
# layer's, platform_browser_heap_check.atz).
# Usage: the check of stylus_recorder.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cp "../tools/editor_host.html" "$W/"
cat > "$W/extra.json" <<'JSON'
[{"until": "host.idle()"},
 {"eval": "(() => { const d = JSON.parse(host.docText()); const s = d.strokes['1'].s; return [host.errors.length, host.levels.length, Object.keys(d.strokes).join(), s.length, s[0].length, s[10][3] > 0.2 && s[10][3] <= 1, s[10][4]].join('|'); })()"},
 {"eval": "host.undo()"},
 {"eval": "Object.keys(JSON.parse(host.docText()).strokes).join()"},
 {"eval": "host.redo()"},
 {"eval": "Object.keys(JSON.parse(host.docText()).strokes).join()"},
 {"eval": "document.querySelectorAll('.ed_button')[1].click(); true"},
 {"until": "host.idle()"},
 {"eval": "document.querySelector('.ed_side .ed_button').click(); true"},
 {"until": "host.idle()"},
 {"eval": "[host.levels.length, Object.keys(JSON.parse(host.docText()).strokes).length].join('|')"},
 {"eval": "host.stop()"},
 {"eval": "host.errors.length"}]
JSON
python3 -I "../tools/editor_strokes.py" "$W/events.json" "$W/extra.json"
got="$(node "../tools/browser.mjs" "$W" --page editor_host.html --until 'host.idle()' --events "$W/events.json" | tr '\n' ' ')"
want='eval: "0|2|1,2|41|12|true|20" eval: true eval: "1" eval: true eval: "1,2" eval: true eval: true eval: "3|0" eval: 0 eval: 0 '
if [ "$got" != "$want" ]; then
    echo "FAIL stylus_recorder: '$got'"; exit 1
fi
echo "ok: stylus_recorder records strokes with their fields, undoes, redoes, clears, fits and stops"
echo "ALL PASS"
