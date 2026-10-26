#!/usr/bin/env sh
# Runs the vec test apps: the llvm app prints `hi` then twenty-one `pass` lines; the wasi app prints `ok` and exits with
# its number of failed checks; the trap apps index an empty vec and must end with a non-zero status (the wasi one
# after printing `before`).
# Usage: ecosystem/tests/verify/verify-vec.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/collections/vec-test.atz" 2>/dev/null)"
want="$(printf 'hi'; for _ in $(seq 21); do printf '\npass'; done)"
if [ "$got" != "$want" ]; then
    echo "FAIL vec-test output:"; echo "$got"; exit 1
fi
echo "ok: vec-test output"
got="$("$AT" run "$E/code/collections/vec-test-wasm.atz" 2>/dev/null)" && status=0 || status=$?
if [ "$status" -ne 0 ] || [ "$got" != "ok" ]; then
    echo "FAIL: vec-test-wasm printed '$got' and exited with $status failed checks"; exit 1
fi
echo "ok: vec-test-wasm"
got="$("$AT" run "$E/code/collections/vec-trap.atz" 2>/dev/null)" && status=0 || status=$?
if [ "$status" -eq 0 ]; then
    echo "FAIL: vec-trap did not trap (status 0, output '$got')"; exit 1
fi
echo "ok: vec-trap trapped (status $status)"
got="$("$AT" run "$E/code/collections/vec-trap-wasm.atz" 2>/dev/null)" && status=0 || status=$?
if [ "$status" -eq 0 ] || [ "$got" != "before" ]; then
    echo "FAIL: vec-trap-wasm printed '$got' and exited with status $status"; exit 1
fi
echo "ok: vec-trap-wasm trapped after 'before' (status $status)"
echo "ALL PASS"
