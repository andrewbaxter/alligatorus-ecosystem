#!/usr/bin/env sh
# Builds calligraphy.atz and runs it in the editor host page (tests/tools/editor-host.html) in headless chromium: two pen
# strokes are recorded (two undo levels), smoothed and painted, and the PNG is written (a valid PNG at 300 dpi);
# dragging a spline node makes an edit based on the stroke's smoothing, clicking the node again makes the next
# channel active, a segment's geometry changes and undoes, and changing the smoothing removes the edit in the same
# undo level (undone together).
# Usage: the check of calligraphy.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cp "../tools/editor-host.html" "$W/"
cat > "$W/extra.json" <<'JSON'
[{"until": "host.idle()"},
 {"eval": "new Promise((ok, fail) => { const t0 = Date.now(); const poll = () => { if (host.files['calligraphy.png'] !== undefined) ok(true); else if (Date.now() - t0 > 60000) fail(new Error('no PNG after 60 s')); else setTimeout(poll, 100); }; poll(); })"},
 {"eval": "[host.errors.length, host.levels.length, Object.keys(JSON.parse(host.docText()).strokes).length, document.querySelectorAll('.ed_status')[1].textContent].join('|')"},
 {"eval": "(() => { const b = host.files['calligraphy.png']; let s = ''; for (const x of b) s += String.fromCharCode(x); return btoa(s); })()"},
 {"eval": "document.querySelectorAll('.ed_layer')[2].click(); true"},
 {"pointer": {"type": "pointerdown", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 150}},
 {"pointer": {"type": "pointermove", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 135}},
 {"pointer": {"type": "pointermove", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"pointer": {"type": "pointerup", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"eval": "(() => { const d = JSON.parse(host.docText()); const s = d.splines['1']; return [Object.keys(d.splines).join(), s.a, host.levels.length].join('|'); })()"},
 {"eval": "encodeURIComponent(host.docText())"},
 {"pointer": {"type": "pointerdown", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"pointer": {"type": "pointerup", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"eval": "document.querySelectorAll('.ed_status')[0].textContent"},
 {"eval": "(() => { const s = document.querySelectorAll('select')[0]; s.selectedIndex = 2; s.dispatchEvent(new Event('change')); const a = JSON.parse(host.docText()).splines['1'].n[0][7]; host.undo(); return [a, JSON.parse(host.docText()).splines['1'].n[0][7]].join('|'); })()"},
 {"eval": "(() => { document.querySelectorAll('.ed_layer')[1].click(); const r = document.querySelectorAll('input[type=range]')[4]; r.value = '2.5'; r.dispatchEvent(new Event('input')); const d = JSON.parse(host.docText()); const after = [Object.keys(d.splines).length, d.smoothing_layer['0'].a].join(','); host.undo(); const u = JSON.parse(host.docText()); return [after, Object.keys(u.splines).length, Object.keys(u.smoothing).length].join('|'); })()"},
 {"eval": "host.errors.length"}]
JSON
python3 -I "../tools/editor-strokes.py" "$W/events.json" "$W/extra.json"
node "../tools/browser.mjs" "$W" --page editor-host.html --until 'host.idle()' --events "$W/events.json" > "$W/out.txt"
# the document with the edit, reopened in a fresh editor (as merman does on the next open): the edit is read back
# from the document alone (no fit yet), and clicking its node works
sed -n '6p' "$W/out.txt" | sed 's/^eval: "\(.*\)"$/\1/' | python3 -I -c 'import sys, urllib.parse; sys.stdout.write(urllib.parse.unquote(sys.stdin.read().strip()))' > "$W/reopen-doc.json"
cat > "$W/reopen-events.json" <<'JSON'
[{"until": "host.idle()"},
 {"eval": "[host.errors.length, Object.keys(JSON.parse(host.docText()).splines).join()].join('|')"},
 {"pointer": {"type": "pointerdown", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"pointer": {"type": "pointerup", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 150, "y": 120}},
 {"eval": "[host.errors.length, document.querySelectorAll('.ed_status')[0].textContent].join('|')"}]
JSON
node "../tools/browser.mjs" "$W" --page "editor-host.html?name=calligraphy.json&docfile=reopen-doc.json" --until 'host.idle()' --events "$W/reopen-events.json" > "$W/reopen.txt"
reopened="$(tr '\n' ' ' < "$W/reopen.txt")"
rm -rf "$W/main.wasm" "$W/frames.json"
sed -n '3p' "$W/out.txt" | sed 's/^eval: "\(.*\)"$/\1/' | base64 -d > "$W/out.png"
png="$(python3 -I -c '
import struct, sys, zlib
d = open(sys.argv[1], "rb").read()
i, out, idat, w, h = 8, [], b"", 0, 0
while i < len(d):
    n = struct.unpack(">I", d[i:i + 4])[0]
    t = d[i + 4:i + 8]
    ok = struct.unpack(">I", d[i + 8 + n:i + 12 + n])[0] == zlib.crc32(d[i + 4:i + 8 + n])
    if t == b"IHDR":
        w, h = struct.unpack(">II", d[i + 8:i + 16])
    if t == b"pHYs":
        out.append(str(struct.unpack(">I", d[i + 8:i + 12])[0]))
    if t == b"IDAT":
        idat += d[i + 8:i + 8 + n]
    # the IDAT chunks (one per deflate block) together hold one zlib stream of the filtered rows
    if t != b"IDAT" or out[-1] != "IDAT":
        out.append(t.decode() + ("" if ok else "!"))
    i += 12 + n
out.append("rows-ok" if len(zlib.decompress(idat)) == h * (1 + 3 * w) else "rows-bad")
print(d[:8] == b"\x89PNG\r\n\x1a\n", " ".join(out))
' "$W/out.png")"
got="$(sed '1d;3d;6d' "$W/out.txt" | tr '\n' ' ')"
want='eval: "0|2|2|Saved calligraphy.png" eval: true eval: "1|1|3" eval: "Pressure" eval: "bezier|catmull" eval: "0,2.5|1|0" eval: 0 '
if [ "$got" != "$want" ] || [ "$png" != "True IHDR 11811 pHYs IDAT IEND rows-ok" ]; then
    echo "FAIL calligraphy: '$got' / '$png'"; exit 1
fi
if [ "$reopened" != 'eval: "0|1" eval: "0|Speed (mm/s)" ' ]; then
    echo "FAIL calligraphy reopen: '$reopened'"; exit 1
fi
echo "ok: calligraphy records, smooths, edits, paints and writes its PNG; edits undo and follow the smoothing"
echo "ALL PASS"
