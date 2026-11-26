#!/usr/bin/env sh
# Builds js_loop_test.atz to a directory and runs its main.js under node: loops left by block returns (plain, valued,
# two returns sharing a slot, nested, and from inside a function) must print the expected lines, and its source map
# must check against its frame sidecar (tests/tools/map_check.mjs).
# Usage: the check of js_loop_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/map_check.mjs" "$W"; then
    echo "FAIL js_loop_test map check"; exit 1
fi
want="count 3
found 5
pick five
nested 29
drain 12"
if [ "$got" != "$want" ]; then
    echo "FAIL js_loop_test run: '$got'"; exit 1
fi
echo "ok: js_loop_test loops and block returns"
echo "ALL PASS"
