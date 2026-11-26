#!/usr/bin/env sh
# Builds js_exception_test.atz to a directory and runs its main.js under node: exceptions thrown by the language and by a
# declared host function are caught, `finally` runs on both paths, an owned value is dropped while an exception
# unwinds, a valued `try` yields its body's value, and the final `panic` escapes its catch (exit 1, `Panic$: boom`).
# Usage: the check of js_exception_test.att (`at test`): $OUT holds the files the test reads from the build.
set -u
W="$OUT"
got="$(node "$W/main.js" 2>"$W/err")"
rc=$?
err="$(cat "$W/err")"
want="ok 1
caught big 5
finally
parse SyntaxError
drop 7
caught big 9
v 1"
if [ "$got" != "$want" ]; then
    echo "FAIL js_exception_test run: '$got'"; exit 1
fi
if [ "$rc" -ne 1 ] || ! printf '%s' "$err" | grep -q 'Panic\$ \[Error\]: boom'; then
    echo "FAIL js_exception_test panic: exit $rc, stderr '$err'"; exit 1
fi
echo "ok: js_exception_test exceptions, finally, unwinding drops, panic"
echo "ALL PASS"
