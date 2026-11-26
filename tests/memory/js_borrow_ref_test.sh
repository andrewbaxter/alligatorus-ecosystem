#!/usr/bin/env sh
# Builds js_borrow_ref_test.atz to a directory and runs its main.js under node: lifetimes.atz borrows on the js target
# (a field written through a mutable borrow passed to a function, a mutating method through one, a shared read of a
# number through a parameter, a level reference over an owned object) must print the expected lines, and its source map
# must check against its frame sidecar (tests/tools/map_check.mjs).
# Usage: the check of js_borrow_ref_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/map_check.mjs" "$W"; then
    echo "FAIL js_borrow_ref_test map check"; exit 1
fi
want="field 5
size 1
shared 3
level 6"
if [ "$got" != "$want" ]; then
    echo "FAIL js_borrow_ref_test run: '$got'"; exit 1
fi
echo "ok: js_borrow_ref_test borrows on js"
echo "ALL PASS"
