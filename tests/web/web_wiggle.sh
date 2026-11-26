#!/usr/bin/env sh
# Builds web_wiggle.atz (llvm, wasm32-browser) and runs it in headless chromium: once frames run, a frame read back
# right after the program's draw (a later animation frame callback of the same frame, the canvas's own WebGL2
# context) must show the square through the uniform block: black at the centre (inside the square, so the
# `resolution` field reached the shader), the 0.5 grey at a corner (outside it), and no errors.
# Usage: the check of web_wiggle.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
cat > "$W/events.json" <<'JSON'
[{"eval": "new Promise((ok) => { let n = 0; const step = () => { if (++n < 5) { requestAnimationFrame(step); return; } const c = document.querySelector('canvas'); const gl = c.getContext('webgl2'); const px = new Uint8Array(4); gl.readPixels(c.width >> 1, c.height >> 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); const mid = px[0]; gl.readPixels(1, 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); ok([c.width > 0, mid, px[0]].join('|')); }; requestAnimationFrame(step); })"}]
JSON
got="$(node "../tools/browser.mjs" "$W" --until "document.querySelector('canvas') !== null" --events "$W/events.json")"
case "$got" in
'eval: "true|0|127"' | 'eval: "true|0|128"') ;;
*) echo "FAIL web_wiggle: '$got'"; exit 1 ;;
esac
echo "ok: web_wiggle draws the square through its uniform block"
echo "ALL PASS"
