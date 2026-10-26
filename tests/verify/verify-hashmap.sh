#!/usr/bin/env sh
# Runs the hash table test apps: the llvm app prints nineteen `pass` lines; the wasi app exits with its failed checks.
# Usage: ecosystem/tests/verify/verify-hashmap.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/collections/hashmap-test.atz" 2>/dev/null)"
want="$(i=0; while [ $i -lt 19 ]; do printf 'pass\n'; i=$((i+1)); done | sed '$ s/$//' | head -c -1)"
if [ "$got" != "$want" ]; then
    echo "FAIL hashmap-test output:"; echo "$got"; exit 1
fi
echo "ok: hashmap-test output"
"$AT" run "$E/code/collections/hashmap-test-wasm.atz" >/dev/null 2>&1 && status=0 || status=$?
if [ "$status" -ne 0 ]; then
    echo "FAIL: hashmap-test-wasm exited with $status failed checks"; exit 1
fi
echo "ok: hashmap-test-wasm"
echo "ALL PASS"
