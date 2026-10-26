#!/usr/bin/env sh
# Compiles the IR-logging values test (values-test-ir.atz) and checks its debug info: llvm-as accepts the metadata
# without discarding it, and the object's DWARF line table maps addresses to lines of the one file frames.json
# (line = frame index + 1 in the module's frame sidecar).
# Usage: ecosystem/tests/verify/verify-llvm-srcmap.sh   (the compiler is `at` on PATH, or the one `AT` names; needs llvm)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
# The IR arrives in the compile log, which a cached compile does not replay: compile into a fresh cache.
ALLIG_CACHE_DIR="$W/cache" "$AT" build "$E/code/core/values-test-ir.atz" 2>&1 >/dev/null \
    | grep -v '^compile \|^pull \|^dirty\|^cache\|^{}$' | sed 's/^log .*(import state [0-9]*): //' > "$W/app.ll"
if ! llvm-as "$W/app.ll" -o "$W/app.bc" 2>"$W/as.err" || grep -q 'invalid debug info' "$W/as.err"; then
    cat "$W/as.err"; rm -rf "$W"; echo "FAIL: llvm-as rejected the debug info"; exit 1
fi
llc -O2 -filetype=obj "$W/app.bc" -o "$W/app.o"
llvm-dwarfdump --debug-line "$W/app.o" > "$W/lines"
rows="$(grep -cE '^0x' "$W/lines" || true)"
if ! grep -q 'name: "frames.json"' "$W/lines" || [ "$rows" -eq 0 ]; then
    rm -rf "$W"; echo "FAIL: no line table over frames.json (rows $rows)"; exit 1
fi
subs="$(grep -c 'DISubprogram' "$W/app.ll")"
rm -rf "$W"
echo "ok: values-test-ir line table ($rows rows, $subs subprograms)"
echo "ALL PASS"
