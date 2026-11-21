#!/usr/bin/env sh
# Builds js-borrow-ref-test-gen.atz to a directory and runs its main.js under node: js-borrow-ref-test's checks plus
# functions js.gen_fn generates over a mutable borrow parameter (a field assigned through it, the borrow passed on to
# another function) must print the expected lines, and its source map must check against its frame sidecar
# (tests/tools/mapcheck.mjs).
# Usage: the check of js-borrow-ref-test-gen.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/mapcheck.mjs" "$W"; then
    echo "FAIL js-borrow-ref-test-gen map check"; exit 1
fi
want="field 5
size 1
shared 3
gen 9
genpass 4
level 6"
if [ "$got" != "$want" ]; then
    echo "FAIL js-borrow-ref-test-gen run: '$got'"; exit 1
fi
echo "ok: js-borrow-ref-test-gen generated functions over borrows on js"
echo "ALL PASS"
