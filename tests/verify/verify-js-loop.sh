#!/usr/bin/env sh
# Builds js-loop-test.atz to a directory and runs its main.js under node: loops left by block returns (plain, valued,
# two returns sharing a slot, nested, and from inside a function) must print the expected lines, and its source map
# must check against its frame sidecar (tests/verify/mapcheck.mjs).
# Usage: ecosystem/tests/verify/verify-js-loop.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-loop-test.atz" --dir "$W" >/dev/null 2>&1
got="$(node "$W/main.js")"
if ! node "$E/tests/verify/mapcheck.mjs" "$W"; then
    rm -rf "$W"; echo "FAIL js-loop-test map check"; exit 1
fi
rm -rf "$W"
want="count 3
found 5
pick five
nested 29
drain 12"
if [ "$got" != "$want" ]; then
    echo "FAIL js-loop-test run: '$got'"; exit 1
fi
echo "ok: js-loop-test loops and block returns"
echo "ALL PASS"
