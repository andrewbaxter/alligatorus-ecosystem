#!/usr/bin/env sh
# Builds editor-canvas-test.atz and runs it in the editor host page (tests/verify/editor-host.html) in headless chromium:
# three canvases and the toolbar, the texture drawn by WebGL2 at the center (red over the top-left quarter), the
# grid and the overlay's circle and line drawn (white only, both canvases blended by difference over the area's fixed
# grey), and a wheel zoom growing the circle.
# Usage: ecosystem/tests/verify/verify-editor-canvas.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node,
# wasm-as, and chromium on PATH or named by CHROMIUM)
set -eu
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
python3 -I "$E/tests/verify/editor-files.py" "$E/code/editor/editor-canvas-test.atz" "$W"
cp "$E/tests/verify/editor-host.html" "$W/"
cat > "$W/events.json" <<'JSON'
[{"eval": "[host.started, host.errors.length, document.querySelectorAll('canvas').length, document.querySelectorAll('.ed_toolbar button').length].join('|')"},
 {"eval": "new Promise(ok => requestAnimationFrame(() => { const cs = document.querySelectorAll('canvas'); const gl = cs[1].getContext('webgl2'); const px = new Uint8Array(4); gl.readPixels((cs[1].width >> 1) - 12, (cs[1].height >> 1) + 12, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); const count = (c) => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; return n; }; window.before = count(cs[2]); ok([px[0] > 150 && px[1] < 100 && px[2] < 100, count(cs[0]) > 1000, window.before > 500].join('|')); }))"},
 {"eval": "(() => { const cs = document.querySelectorAll('canvas'); const d = cs[2].getContext('2d').getImageData(0, 0, cs[2].width, cs[2].height).data; let other = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3] && (d[i] != 255 || d[i + 1] != 255 || d[i + 2] != 255)) other++; return [getComputedStyle(cs[0]).mixBlendMode, getComputedStyle(cs[1]).mixBlendMode, getComputedStyle(cs[2]).mixBlendMode, getComputedStyle(cs[0].parentElement).backgroundColor, other].join('|'); })()"},
 {"eval": "(() => { const c = document.querySelectorAll('canvas')[2]; const r = c.getBoundingClientRect(); c.dispatchEvent(new WheelEvent('wheel', {deltaY: -500, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, bubbles: true, cancelable: true})); return true; })()"},
 {"wait": 200},
 {"eval": "new Promise(ok => requestAnimationFrame(() => { const c = document.querySelectorAll('canvas')[2]; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; ok(n > window.before * 1.5); }))"},
 {"eval": "(() => { document.querySelector('.ed_app').style.flex = '0 0 400px'; return new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => ok(document.querySelectorAll('canvas')[2].width)))); })()"},
 {"eval": "host.errors.length"}]
JSON
got="$(node "$E/tests/verify/browser.mjs" "$W" --page editor-host.html --wait 2500 --events "$W/events.json" | tr '\n' ' ')"
rm -rf "$W"
want='eval: "true|0|3|3" eval: "true|true|true" eval: "difference|normal|difference|rgb(200, 200, 200)|0" eval: true eval: true eval: 400 eval: 0 '
if [ "$got" != "$want" ]; then
    echo "FAIL editor-canvas-test: '$got'"; exit 1
fi
echo "ok: editor-canvas-test draws the texture, grid and overlay, and zooms"
echo "ALL PASS"
