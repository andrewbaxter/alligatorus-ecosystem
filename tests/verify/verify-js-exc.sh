#!/usr/bin/env sh
# Builds js-exc-test.atz to a directory and runs its main.js under node: exceptions thrown by the language and by a
# declared host function are caught, `finally` runs on both paths, an owned value is dropped while an exception
# unwinds, a valued `try` yields its body's value, and the final `panic` escapes its catch (exit 1, `Panic$: boom`).
# Usage: ecosystem/tests/verify/verify-js-exc.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -u
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-exc-test.atz" --dir "$W" >/dev/null 2>&1 || { rm -rf "$W"; echo "FAIL build"; exit 1; }
got="$(node "$W/main.js" 2>"$W/err")"
rc=$?
err="$(cat "$W/err")"
rm -rf "$W"
want="ok 1
caught big 5
finally
parse SyntaxError
drop 7
caught big 9
v 1"
if [ "$got" != "$want" ]; then
    echo "FAIL js-exc-test run: '$got'"; exit 1
fi
if [ "$rc" -ne 1 ] || ! printf '%s' "$err" | grep -q 'Panic\$ \[Error\]: boom'; then
    echo "FAIL js-exc-test panic: exit $rc, stderr '$err'"; exit 1
fi
echo "ok: js-exc-test exceptions, finally, unwinding drops, panic"
echo "ALL PASS"
