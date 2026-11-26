#!/usr/bin/env sh
# Checks css_test.atz's build: the stylesheet is exactly css_test.expected.css (every declaration through css.atz's
# grammar check, the generated class names, dynamic numbers, nesting, at-rules), and its source map maps every line
# to a frame of the sidecar (tests/tools/map_check.mjs).
# Usage: the check of css_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
if ! cmp -s "$OUT/style.css" css_test.expected.css; then
    diff css_test.expected.css "$OUT/style.css" || true
    echo "FAIL css_test stylesheet text"; exit 1
fi
if ! node "../tools/map_check.mjs" "$OUT" --text style.css; then
    echo "FAIL css_test map check"; exit 1
fi
echo "ok: css_test stylesheet and map"
echo "ALL PASS"
