#!/usr/bin/env sh
# Checks that a build's log file mentions a text: `log_contains.sh LOG TEXT`, where LOG is the test's `log` file name
# (under $OUT).
set -eu
grep -F -q -- "$2" "$OUT/$1"
