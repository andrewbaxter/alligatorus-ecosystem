#!/usr/bin/env sh
# Runs the wasm heap test app (wasmtime via `at run`); its exit status is the number of failed checks.
# Usage: ecosystem/tests/verify/verify-wasm-alloc.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
if "$AT" run "$E/code/wasm/wasm-alloc-test.atz" 2>/dev/null; then
    echo "ALL PASS"
else
    echo "FAIL: wasm-alloc-test exited with $? failed checks"; exit 1
fi
