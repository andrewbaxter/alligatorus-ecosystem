#!/usr/bin/env sh
# Runs the shared pointer test apps: each exits with its destroy count, expected 3; the llvm app also prints `end`
# then one `destroy` per freed block (a constant-string dependency); the wasi app reads the expected count from a
# constant data dependency.
# Usage: ecosystem/tests/verify/verify-shared.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/memory/shared-test.atz" 2>/dev/null)" && status=0 || status=$?
want="$(printf 'end\ndestroy\ndestroy\ndestroy')"
if [ "$got" != "$want" ] || [ "$status" -ne 3 ]; then
    echo "FAIL shared-test: output '$got', destroyed $status blocks, expected 3"; exit 1
fi
echo "ok: shared-test output and destroy count"
"$AT" run "$E/code/memory/shared-test-wasm.atz" 2>/dev/null && status=0 || status=$?
if [ "$status" -ne 3 ]; then
    echo "FAIL: shared-test-wasm destroyed $status blocks, expected 3"; exit 1
fi
echo "ok: shared-test-wasm destroy count"
echo "ALL PASS"
