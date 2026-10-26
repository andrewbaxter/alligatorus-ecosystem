#!/usr/bin/env sh
# Runs the destructor test app and checks its output (including an owned parameter destroyed when its function
# returns and owned values returned by a function), then checks that moving an owned binding in only one branch is
# rejected at compile time.
# Usage: ecosystem/tests/verify/verify-destructor.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
got="$("$AT" run "$E/code/memory/destructor-test.atz" 2>/dev/null)"
want="$(printf 'A\nA\nC\nD\nA2\nend\nD2\nB\nA2')"
if [ "$got" != "$want" ]; then
    echo "FAIL destructor-test output:"; echo "$got"; exit 1
fi
echo "ok: destructor-test output"
if "$AT" build "$E/code/memory/destructor-test-err.atz" 2>/dev/null | grep -q 'moved in some branches'; then
    echo "ok: conditional move rejected"
else
    echo "FAIL: destructor-test-err did not report the conditional move"; exit 1
fi
if "$AT" build "$E/code/memory/destructor-test-err-loan.atz" 2>/dev/null | grep -q 'returns a borrow (.*) of its own'; then
    echo "ok: returned borrow of a local rejected"
else
    echo "FAIL: destructor-test-err-loan did not report the returned borrow"; exit 1
fi
"$AT" run "$E/code/memory/destructor-test-wasm.atz" 2>/dev/null && status=0 || status=$?
if [ "$status" -ne 5 ]; then
    echo "FAIL: destructor-test-wasm destroyed $status blocks, expected 5"; exit 1
fi
echo "ok: destructor-test-wasm destroy count"
echo "ALL PASS"
