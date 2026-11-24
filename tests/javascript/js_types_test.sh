#!/usr/bin/env sh
# Builds js_types_test.atz to a directory and runs its main.js under node: the typed js target's operators and
# conversions must print js's results, and its source map must check against its frame sidecar (tests/tools/map_check.mjs).
# Usage: the check of js_types_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/map_check.mjs" "$W"; then
    echo "FAIL js_types_test map check"; exit 1
fi
want="number div 3.5
number mod -1
number big 2147483648
number ushr 15
number shl -2147483648
number and 3
bigint mul 18446744073709551616
bigint div 3
bigint mod -1
trunc 21
to_float 2.5
bool true
string lt true
string add ab
clamp 10
if 3"
if [ "$got" != "$want" ]; then
    echo "FAIL js_types_test run: '$got'"; exit 1
fi
echo "ok: js_types_test operators and conversions"
echo "ALL PASS"
