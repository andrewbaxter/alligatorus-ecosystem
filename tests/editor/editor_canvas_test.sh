#!/usr/bin/env sh
# Builds editor_canvas_test.atz and runs it in the editor host page (tests/tools/editor_host.html) in headless chromium
# (frames run on demand: a pointer event asks for one, and the GL canvas is read in the frame that drew it; a resize
# is observed one frame later, the redraw the frame after):
# three canvases and the toolbar, the texture drawn by WebGL2 at the center (red over the top-left quarter), the
# grid and the overlay's circle and line drawn (white only, both canvases blended by difference over the area's fixed
# grey), and a wheel zoom growing the circle.
# A left press reaches the child as world coordinates, logged with the view's rectangle (both checked against the
# canvas's size and the initial scale); the filled triangle the frame draws under the circle is read back.
# A middle-button drag pans; a cancelled pointer (pointercancel after the press) ends the pan without moving the view
# (the picture settles to what it was after the press), and a drag released normally moves it. A texture upload
# from a byte vec of a length other than w * h * 4 traps (canvas_texture_set and canvas_texture_sub_image, through the test's exports).
# Usage: the check of editor_canvas_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cp "../tools/editor_host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelectorAll('canvas').length, document.querySelectorAll('.ed_toolbar button').length].join('|')"},
 {"eval": "document.querySelectorAll('canvas')[2].dispatchEvent(new PointerEvent('pointermove', {clientX: 1, clientY: 1, bubbles: true})); new Promise(ok => requestAnimationFrame(() => { const cs = document.querySelectorAll('canvas'); const gl = cs[1].getContext('webgl2'); const px = new Uint8Array(4); gl.readPixels((cs[1].width >> 1) - 12, (cs[1].height >> 1) + 12, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); const count = (c) => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; return n; }; window.before = count(cs[2]); ok([px[0] > 150 && px[1] < 100 && px[2] < 100, count(cs[0]) > 1000, window.before > 500].join('|')); }))"},
 {"mouse": {"type": "mousePressed", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 100, "y": 100, "button": "left"}},
 {"mouse": {"type": "mouseReleased", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 100, "y": 100, "button": "left"}},
 {"eval": "(() => { const c = document.querySelectorAll('canvas')[2]; const p = JSON.parse(host.logs[host.logs.length - 1]); const s = 96 / 25.4; const ex = (100 - c.clientWidth / 2) / s, ey = (100 - c.clientHeight / 2) / s; const vw = c.clientWidth / s, vh = c.clientHeight / s; return Math.abs(p[0] - ex) < 0.01 && Math.abs(p[1] - ey) < 0.01 && Math.abs(p[4] - p[2] - vw) < 0.01 && Math.abs(p[5] - p[3] - vh) < 0.01 && Math.abs(p[2] + vw / 2) < 0.01; })()"},
 {"eval": "(() => { const c = document.querySelectorAll('canvas')[2]; const s = 96 / 25.4 * (c.width / c.clientWidth); const d = c.getContext('2d').getImageData(Math.round(c.width / 2), Math.round(c.height / 2 + 25 * s), 1, 1).data; return d[3] > 0; })()"},
 {"eval": "(() => { const cs = document.querySelectorAll('canvas'); const d = cs[2].getContext('2d').getImageData(0, 0, cs[2].width, cs[2].height).data; let other = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3] && (d[i] != 255 || d[i + 1] != 255 || d[i + 2] != 255)) other++; return [getComputedStyle(cs[0]).mixBlendMode, getComputedStyle(cs[1]).mixBlendMode, getComputedStyle(cs[2]).mixBlendMode, getComputedStyle(cs[0].parentElement).backgroundColor, other].join('|'); })()"},
 {"eval": "(() => { const c = document.querySelectorAll('canvas')[2]; const r = c.getBoundingClientRect(); c.dispatchEvent(new WheelEvent('wheel', {deltaY: -500, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, bubbles: true, cancelable: true})); return true; })()"},
 {"until": "host.idle()"},
 {"eval": "new Promise(ok => requestAnimationFrame(() => { const c = document.querySelectorAll('canvas')[2]; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; ok(n > window.before * 1.5); }))"},
 {"eval": "(() => { document.querySelector('.ed_app').style.flex = '0 0 400px'; return new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => ok(document.querySelectorAll('canvas')[2].width))))); })()"},
 {"eval": "(() => { const c = document.querySelectorAll('canvas')[2]; window.sum = () => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let s = 0; for (let i = 0; i < d.length; i += 97) s = (s + d[i] * (i % 251)) | 0; return s; }; const frame = () => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(ok))); window.settle = async () => { let a = window.sum(); for (let i = 0; i < 30; i++) { await frame(); const b = window.sum(); if (b === a) return b; a = b; } throw new Error('the canvas did not settle'); }; return window.settle().then(() => true); })()"},
 {"mouse": {"type": "mousePressed", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 100, "y": 100, "button": "middle"}},
 {"eval": "window.settle().then(s => { window.sp = s; return true; })"},
 {"eval": "document.querySelectorAll('canvas')[2].dispatchEvent(new PointerEvent('pointercancel', {pointerId: 1, bubbles: true, clientX: 0, clientY: 0})); true"},
 {"mouse": {"type": "mouseMoved", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 137, "y": 100, "button": "middle"}},
 {"mouse": {"type": "mouseReleased", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 137, "y": 100, "button": "middle"}},
 {"eval": "window.settle().then(s => s === window.sp)"},
 {"mouse": {"type": "mousePressed", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 100, "y": 100, "button": "middle"}},
 {"eval": "window.settle().then(s => { window.sp = s; return true; })"},
 {"mouse": {"type": "mouseMoved", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 137, "y": 100, "button": "middle"}},
 {"mouse": {"type": "mouseReleased", "target": ".ed_canvas canvas:nth-of-type(3)", "x": 137, "y": 100, "button": "middle"}},
 {"eval": "window.settle().then(s => s !== window.sp)"},
 {"eval": "host.logs.length"},
 {"eval": "host.errors.length"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --page editor_host.html --until 'host.idle()' --events "$W/events.json" | tr '\n' ' ')"
want='eval: "true|0|3|3" eval: "true|true|true" eval: true eval: true eval: "difference|normal|difference|rgb(200, 200, 200)|0" eval: true eval: true eval: 400 eval: true eval: true eval: true eval: true eval: true eval: true eval: 2 eval: 0 '
if [ "$got" != "$want" ]; then
    echo "FAIL editor_canvas_test: '$got'"; exit 1
fi
# The texture uploads read exactly w * h * 4 bytes: each export uploads from the right length, then (a page of its own:
# a trap leaves the app as it was mid-call) from one byte less, which traps.
for case in "tex_set_n 16" "tex_sub_n 4"; do
    set -- $case
    cat > "$W/trap.json" <<JSON
[{"eval": "host.instance.exports.$1($2); host.errors.length"},
 {"eval": "(() => { try { host.instance.exports.$1($2 - 1); return 'returned'; } catch (e) { return String(e); } })()"}]
JSON
    got="$(node "../tools/browser.mjs" "$W" --page editor_host.html --until 'host.idle()' --events "$W/trap.json" | tr '\n' ' ')"
    if [ "$got" != 'eval: 0 eval: "RuntimeError: unreachable" ' ]; then
        echo "FAIL editor_canvas_test $1: '$got'"; exit 1
    fi
done
echo "ok: editor_canvas_test draws the texture, grid and overlay, and zooms; a texture upload of another length traps"
echo "ALL PASS"
