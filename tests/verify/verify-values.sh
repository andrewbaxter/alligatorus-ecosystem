#!/usr/bin/env sh
# Runs the values test apps; each checks `values.hash` against the published SipHash-1-3 vector itself and exits 0
# on a match (1 otherwise).
# Usage: ecosystem/tests/verify/verify-values.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
for app in values-test values-test-wasm; do
    if "$AT" run "$E/code/core/$app.atz" >/dev/null 2>&1; then
        echo "ok: $app siphash vector"
    else
        echo "FAIL: $app hash differs from the vector"; exit 1
    fi
done
echo "ALL PASS"
