#!/usr/bin/env sh
# Builds js-types-test.atz to a directory and runs its main.js under node: the typed js target's operators and
# conversions must print js's results, and its source map must check against its frame sidecar (tests/verify/mapcheck.mjs).
# Usage: ecosystem/tests/verify/verify-js-types.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-types-test.atz" --dir "$W" >/dev/null 2>&1
got="$(node "$W/main.js")"
if ! node "$E/tests/verify/mapcheck.mjs" "$W"; then
    rm -rf "$W"; echo "FAIL js-types-test map check"; exit 1
fi
rm -rf "$W"
want="number div 3.5
number mod -1
number big 2147483648
number ushr 15
number shl -2147483648
number and 3
bigint mul 18446744073709551616
bigint div 3
bigint mod -1
to_bigint 21
to_number 2.5
bool true
string lt true
string add ab
clamp 10
if 3"
if [ "$got" != "$want" ]; then
    echo "FAIL js-types-test run: '$got'"; exit 1
fi
echo "ok: js-types-test operators and conversions"
echo "ALL PASS"
