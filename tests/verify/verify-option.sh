#!/usr/bin/env sh
# Runs the tuple and option test apps: each llvm app prints `pass` per check (twelve for tuple-test, twenty-seven
# for option-test); each wasi app exits with its number of failed checks.
# Usage: ecosystem/tests/verify/verify-option.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
for app in tuple-test:12 option-test:27; do
    n="${app#*:}"; app="${app%:*}"
    want="$(yes pass | head -n "$n")"
    got="$("$AT" run "$E/code/collections/$app.atz" 2>/dev/null)"
    if [ "$got" != "$want" ]; then
        echo "FAIL $app output:"; echo "$got"; exit 1
    fi
    echo "ok: $app output"
    "$AT" run "$E/code/collections/$app-wasm.atz" >/dev/null 2>&1 && status=0 || status=$?
    if [ "$status" -ne 0 ]; then
        echo "FAIL: $app-wasm exited with $status failed checks"; exit 1
    fi
    echo "ok: $app-wasm"
done
echo "ALL PASS"
