#!/usr/bin/env sh
# Compares a build's log file with its expected text: `log_diff.sh LOG EXPECTED`, where LOG is the test's `log`
# file name (under $OUT) and EXPECTED a file beside the .att (the check's working directory).
set -eu
diff "$2" "$OUT/$1"
