#!/usr/bin/env sh
# Runs a hello-web build (the module ATZ, the first argument: wat or llvm) in headless chromium on a page whose body is
# gone before `_start` runs, so `_start` traps at its `none` case: the trap's browser stack frame
# (`main.wasm:wasm-function[N]:0xOFFSET`) must resolve through main.wasm.map and frames.json (tests/tools/wasm-frame.mjs)
# to a frame chain whose root, an expression of the program, is the trap call (tests/tools/locate.py over ATZ).
# Usage: the check of hello-web-trap.att and hello-web-trap-llvm.att (`at test`): $OUT holds the files the test reads.
set -eu
W="$OUT"
ATZ="$1"
cat > "$W/trap.html" <<'HTML'
<!doctype html>
<html>
<head><meta charset="utf-8"><script src="main.js"></script></head>
<body><script>document.body.remove();</script></body>
</html>
HTML
node "../tools/browser.mjs" "$W" --page trap.html --until 'document.body === null' --expr 'true' > "$W/run.txt"
if ! grep -q 'RuntimeError: unreachable' "$W/run.txt"; then
    echo "FAIL hello-web-trap: no trap: $(cat "$W/run.txt")"; exit 1
fi
node "../tools/wasm-frame.mjs" "$W" "$W/run.txt" > "$W/chain.txt"
root="$(tail -n 1 "$W/chain.txt" | cut -d' ' -f2)"
hit="$(cd ../.. && python3 -I tests/tools/locate.py "$ATZ" "$root" | grep HIT)"
case "$hit" in
    *'"trap"'*) ;;
    *) echo "FAIL hello-web-trap: the root frame (expr $root) is not the trap call: $hit"; exit 1 ;;
esac
echo "ok: hello-web-trap resolved the trap's stack frame to the trap call (expr $root, $(wc -l < "$W/chain.txt") frames)"
echo "ALL PASS"
