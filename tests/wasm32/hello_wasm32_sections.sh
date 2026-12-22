#!/usr/bin/env sh
# Checks the sections of a WASI module (hello_wasm32.atz built on platform_wasi_heap_check.atz, the test layer over
# platform_wasi.atz's link): the link strips the DWARF, so no `.debug_*` custom section ships, while the name section
# stays (a trap's backtrace names the functions). Needs wabt's wasm-objdump.
# Usage: the check of hello_wasm32_sections.att (`at test`): $OUT/app.wasm is the built module.
set -eu
W="$OUT"
wasm-objdump -h "$W/app.wasm" > "$W/sections"
if grep -q '\.debug_' "$W/sections"; then
    cat "$W/sections"; echo "FAIL hello_wasm32_sections: DWARF sections ship in the module"; exit 1
fi
if ! grep -q '"name"' "$W/sections"; then
    cat "$W/sections"; echo "FAIL hello_wasm32_sections: no name section"; exit 1
fi
echo "ok: hello_wasm32_sections: no DWARF, name section kept"
echo "ALL PASS"
