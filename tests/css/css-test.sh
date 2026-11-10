#!/usr/bin/env sh
# Checks css-test.atz's build: the stylesheet is exactly css-test.expected.css (every declaration through css.atz's
# grammar check, the generated class names, runtime numbers, nesting, at-rules), and its source map maps every line
# to a frame of the sidecar (tests/tools/mapcheck.mjs).
# Usage: the check of css-test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
if ! cmp -s "$OUT/style.css" css-test.expected.css; then
    diff css-test.expected.css "$OUT/style.css" || true
    echo "FAIL css-test stylesheet text"; exit 1
fi
if ! node "../tools/mapcheck.mjs" "$OUT" --text style.css; then
    echo "FAIL css-test map check"; exit 1
fi
echo "ok: css-test stylesheet and map"
echo "ALL PASS"
