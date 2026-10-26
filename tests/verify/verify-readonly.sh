#!/usr/bin/env sh
# Runs the read-only/sealed test app, then checks that assigning a read-only value, and a sealed value after
# sealing, are rejected at compile time.
# Usage: ecosystem/tests/verify/verify-readonly.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/memory/readonly-test.atz" 2>/dev/null)"
if [ "$got" != "ok" ]; then
    echo "FAIL readonly-test output: '$got'"; exit 1
fi
echo "ok: readonly-test output"
if "$AT" build "$E/code/memory/readonly-test-err-ro.atz" 2>/dev/null | grep -q 'cannot be assigned'; then
    echo "ok: read-only assignment rejected"
else
    echo "FAIL: readonly-test-err-ro did not report the assignment"; exit 1
fi
if "$AT" build "$E/code/memory/readonly-test-err-sealed.atz" 2>/dev/null | grep -q 'sealed .* cannot be assigned'; then
    echo "ok: assignment after seal rejected"
else
    echo "FAIL: readonly-test-err-sealed did not report the assignment"; exit 1
fi
echo "ALL PASS"
