#!/usr/bin/env sh
# Builds js-srcmap-test.atz to a directory and checks its source map against its frame sidecar (tests/tools/mapcheck.mjs):
# every mapped line names a frame, and the statements a const function expanded carry the call as their parent frame.
# Usage: the check of js-srcmap-test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
if ! node "../tools/mapcheck.mjs" "$W" --parents; then
    echo "FAIL js-srcmap-test map check"; exit 1
fi
echo "ok: js-srcmap-test map and frame chain"
echo "ALL PASS"
