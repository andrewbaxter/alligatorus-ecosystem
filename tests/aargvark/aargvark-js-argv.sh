#!/usr/bin/env sh
# The check of aargvark-js-argv.att: the built app's node entry point (aargvark-js's `main`, the Rust crate's
# `vark()`) over the readme syntax, run with real command lines: a value is returned (the app prints its debug text),
# `-h` prints help and exits 0, an invalid line reports on stderr and exits 1, and `AARGVARK_COMPLETE` completes.
set -eu
M="$OUT/main.js"
fail() {
    echo "FAIL aargvark-js-argv: $*"
    exit 1
}
# run EXPECTED_STATUS EXPECTED_STDOUT EXPECTED_STDERR_FIRST_LINE ARGS...: one run, stdout and stderr captured
run() {
    want_status="$1"
    want_out="$2"
    want_err="$3"
    shift 3
    set +e
    node "$M" "$@" >"$OUT/o" 2>"$OUT/e"
    status=$?
    set -e
    [ "$status" = "$want_status" ] || fail "$*: status $status, want $want_status"
    [ "$(cat "$OUT/o")" = "$want_out" ] || fail "$*: stdout $(cat "$OUT/o")"
    [ "$(head -n 1 "$OUT/e")" = "$want_err" ] || fail "$*: stderr $(cat "$OUT/e")"
}
run 0 'value({debug: true, config: none, server_name: "prod", command: stop({message: "bye now", force: true})})' '' \
    --debug prod stop 'bye now' --force
run 0 'value({debug: false, config: some("-x"), server_name: "prod", command: start({})})' '' --config -x prod start
run 1 '' 'Error parsing arguments.' prod
grep -q '^ \* missing subcommand, one of: start, restart, stop$' "$OUT/e" || fail "prod: $(cat "$OUT/e")"
help="$(cat <<'HELP'
Usage: ultrathon stop <message> [flags]

    Stop all tasks, then stop the server.

    <message>: <string>    Message to send users before stopping.
    [--force]              Force the server to stop even if there are pending tasks.
    [--debug]              Enable verbose log output (from ultrathon)
HELP
)"
run 0 "$help" '' prod stop -h
export AARGVARK_COMPLETE=partial
run 0 "$(printf 'start\nstop')" '' ultrathon prod st
export AARGVARK_COMPLETE=empty
run 0 "$(printf -- '--force\n--debug')" '' ultrathon prod stop m
export AARGVARK_COMPLETE=bogus
run 1 '' 'Invalid value for AARGVARK_COMPLETE' ultrathon
unset AARGVARK_COMPLETE
# on a terminal (a pty from util-linux `script`) help is styled with ANSI escapes, unless NO_COLOR is set
script -qec "node $M prod stop -h" /dev/null >"$OUT/t"
grep -q "$(printf '\033')\[1m--force" "$OUT/t" || fail "help on a terminal is not styled"
NO_COLOR=1 script -qec "node $M prod stop -h" /dev/null >"$OUT/t"
grep -q "$(printf '\033')" "$OUT/t" && fail "help is styled though NO_COLOR is set"
exit 0
