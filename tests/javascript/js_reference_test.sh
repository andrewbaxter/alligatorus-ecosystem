#!/usr/bin/env sh
# Builds js_reference_test.atz to a directory and runs its main.js under node: the reference aspect on the js target
# (a shared read, an assignment through a mutable reference, a field written through a kept mutable reference to an
# object) must print the expected lines, and its source map must check against its frame sidecar (tests/tools/map_check.mjs).
# Usage: the check of js_reference_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/map_check.mjs" "$W"; then
    echo "FAIL js_reference_test map check"; exit 1
fi
want="shared 5
assign 7
through 7
field 11"
if [ "$got" != "$want" ]; then
    echo "FAIL js_reference_test run: '$got'"; exit 1
fi
echo "ok: js_reference_test reference aspect"
echo "ALL PASS"
