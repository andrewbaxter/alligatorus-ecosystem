#!/usr/bin/env sh
# Builds js_declarations_app_test.atz, which imports a js object type declared (referring to itself) in js_declarations_test.atz,
# and runs its main.js under node: the type crossed the module boundary with its members.
# Usage: the check of js_declarations_app_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
want="parent a
root"
if [ "$got" != "$want" ]; then
    echo "FAIL js_declarations_app_test run: '$got'"; exit 1
fi
echo "ok: js_declarations_app_test cyclic object type across modules"
echo "ALL PASS"
