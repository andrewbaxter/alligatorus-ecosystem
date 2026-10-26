#!/usr/bin/env sh
# Builds js-srcmap-test.atz to a directory and checks its source map against its frame sidecar (tests/verify/mapcheck.mjs):
# every mapped line names a frame, and the statements a const function expanded carry the call as their parent frame.
# Usage: ecosystem/tests/verify/verify-js-srcmap.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/javascript/js-srcmap-test.atz" --dir "$W" >/dev/null 2>&1
if ! node "$E/tests/verify/mapcheck.mjs" "$W" --parents; then
    rm -rf "$W"; echo "FAIL js-srcmap-test map check"; exit 1
fi
rm -rf "$W"
echo "ok: js-srcmap-test map and frame chain"
echo "ALL PASS"
