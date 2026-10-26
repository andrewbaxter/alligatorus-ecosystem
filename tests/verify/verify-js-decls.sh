#!/usr/bin/env sh
# Builds js-decls-app-test.atz, which imports a js object type declared (referring to itself) in js-decls-test.atz,
# and runs its main.js under node: the type crossed the module boundary with its members.
# Usage: ecosystem/tests/verify/verify-js-decls.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-decls-app-test.atz" --dir "$W" >/dev/null 2>&1
got="$(node "$W/main.js")"
rm -rf "$W"
want="parent a
root"
if [ "$got" != "$want" ]; then
    echo "FAIL js-decls-app-test run: '$got'"; exit 1
fi
echo "ok: js-decls-app-test cyclic object type across modules"
echo "ALL PASS"
