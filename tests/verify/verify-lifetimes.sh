#!/usr/bin/env sh
# Runs the lifetimes test app (owners dropped in descending level order) and checks that the reversed order is
# rejected at compile time.
# Usage: ecosystem/tests/verify/verify-lifetimes.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/memory/lifetimes-test.atz" 2>/dev/null)"
if [ "$got" != "ok" ]; then
    echo "FAIL lifetimes-test output: '$got'"; exit 1
fi
echo "ok: lifetimes-test output"
if "$AT" build "$E/code/memory/lifetimes-test-err.atz" 2>/dev/null | grep -q 'is still alive'; then
    echo "ok: wrong drop order rejected"
else
    echo "FAIL: lifetimes-test-err did not report the drop order"; exit 1
fi
echo "ALL PASS"
