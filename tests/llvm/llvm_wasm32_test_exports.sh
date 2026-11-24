#!/usr/bin/env sh
# Checks the built module of llvm_wasm32_test.atz (a WASI command): `export_host_fn` exports `pair_of` to the host
# under its name, and the call through the function pointer is wasm's `call_indirect`. Needs wabt's wasm-objdump.
# Usage: the check of llvm_wasm32_test_exports.att (`at test`): $OUT/app.wasm is the built module.
set -eu
W="$OUT"
wasm-objdump -x "$W/app.wasm" > "$W/sections"
if ! grep -q -- '-> "pair_of"' "$W/sections"; then
    grep -i export "$W/sections"; echo "FAIL llvm_wasm32_test_exports: pair_of is not exported"; exit 1
fi
wasm-objdump -d "$W/app.wasm" > "$W/code"
if ! grep -q 'call_indirect' "$W/code"; then
    echo "FAIL llvm_wasm32_test_exports: no call_indirect"; exit 1
fi
echo "ok: llvm_wasm32_test_exports: pair_of exported, call_indirect present"
echo "ALL PASS"
