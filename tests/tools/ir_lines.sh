#!/usr/bin/env sh
# Checks the debug info of an IR-logging llvm test (the `-ir` module variants): llvm-as accepts the metadata without
# discarding it, and the object's DWARF line table maps addresses to lines of the one file frames.json (line = frame
# index + 1 in the module's frame sidecar).
# Usage: the check of an `-ir` test (`at test`), the target triple the argument: $OUT/app.ll is the IR the compile
# logged. Needs llvm.
set -eu
W="$OUT"
TRIPLE="$1"
if ! llvm-as "$W/app.ll" -o "$W/app.bc" 2>"$W/as.err" || grep -q 'invalid debug info' "$W/as.err"; then
    cat "$W/as.err"; echo "FAIL: llvm-as rejected the debug info"; exit 1
fi
llc -O2 -mtriple="$TRIPLE" -filetype=obj "$W/app.bc" -o "$W/app.o"
llvm-dwarfdump --debug-line "$W/app.o" > "$W/lines"
rows="$(grep -cE '^0x' "$W/lines" || true)"
if ! grep -q 'name: "frames.json"' "$W/lines" || [ "$rows" -eq 0 ]; then
    echo "FAIL: no line table over frames.json (rows $rows)"; exit 1
fi
subs="$(grep -c 'DISubprogram' "$W/app.ll")"
echo "ok: ir line table ($rows rows, $subs subprograms)"
echo "ALL PASS"
