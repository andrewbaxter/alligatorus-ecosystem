#!/usr/bin/env sh
# Builds js_source_map_test.atz to a directory and checks its source map against its frame sidecar (tests/tools/map_check.mjs):
# every mapped line names a frame, and the statements a const function expanded carry the call as their parent frame.
# Usage: the check of js_source_map_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
if ! node "../tools/map_check.mjs" "$W" --parents; then
    echo "FAIL js_source_map_test map check"; exit 1
fi
echo "ok: js_source_map_test map and frame chain"
echo "ALL PASS"
