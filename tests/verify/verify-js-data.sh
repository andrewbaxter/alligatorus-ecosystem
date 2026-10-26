#!/usr/bin/env sh
# Builds js-data-test.atz to a directory and runs its main.js under node: the typed js target's arrays, objects,
# methods and unions must print the expected lines, and its source map must check against its frame sidecar
# (tests/verify/mapcheck.mjs).
# Usage: ecosystem/tests/verify/verify-js-data.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-data-test.atz" --dir "$W" >/dev/null 2>&1
got="$(node "$W/main.js")"
if ! node "$E/tests/verify/mapcheck.mjs" "$W"; then
    rm -rf "$W"; echo "FAIL js-data-test map check"; exit 1
fi
rm -rf "$W"
want="len 4
sum 10
elem 2
set 9
point 3
json {\"x\":1,\"y\":2,\"next\":null}
q.next 1
p.next none
map a 5
map zz missing
size 1"
if [ "$got" != "$want" ]; then
    echo "FAIL js-data-test run: '$got'"; exit 1
fi
echo "ok: js-data-test arrays, objects, methods and unions"
echo "ALL PASS"
