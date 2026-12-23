#!/usr/bin/env sh
# The check of aargvark_llvm_argv_wasm32_unknown_wasi.att: the built WASI app's entry point (aargvark_llvm's `main`, the Rust crate's
# `vark()`) over the readme syntax, run by wasmtime with real command lines (the environment through `--env`): a value
# is returned (the app prints its debug text), `-h` prints help and exits 0, an invalid line reports on stderr and
# exits 1, and `AARGVARK_COMPLETE` completes.
set -eu
M="$OUT/app.wasm"
fail() {
    echo "FAIL aargvark_llvm_argv_wasm32_unknown_wasi: $*"
    exit 1
}
# run EXPECTED_STATUS EXPECTED_STDOUT EXPECTED_STDERR_FIRST_LINE ENV ARGS...: one run (ENV: `--env` assignments, or
# empty), stdout and stderr captured
run() {
    want_status="$1"
    want_out="$2"
    want_err="$3"
    env_arg="$4"
    shift 4
    set +e
    if [ -n "$env_arg" ]; then
        wasmtime run --env "$env_arg" "$M" "$@" >"$OUT/o" 2>"$OUT/e"
    else
        wasmtime run "$M" "$@" >"$OUT/o" 2>"$OUT/e"
    fi
    status=$?
    set -e
    [ "$status" = "$want_status" ] || fail "$*: status $status, want $want_status: $(cat "$OUT/e")"
    [ "$(cat "$OUT/o")" = "$want_out" ] || fail "$*: stdout $(cat "$OUT/o")"
    [ "$(head -n 1 "$OUT/e")" = "$want_err" ] || fail "$*: stderr $(cat "$OUT/e")"
}
run 0 'value({debug: true, config: none, server_name: "prod", command: stop({message: "bye now", force: true})})' '' '' \
    --debug prod stop 'bye now' --force
run 0 'value({debug: false, config: some("-x"), server_name: "prod", command: start({})})' '' '' --config -x prod start
run 1 '' 'Error parsing arguments.' '' prod
grep -q '^ \* missing subcommand, one of: start, restart, stop$' "$OUT/e" || fail "prod: $(cat "$OUT/e")"
help="$(cat <<'HELP'
Usage: ultrathon stop <message> [flags]

    Stop all tasks, then stop the server.

    <message>: <string>    Message to send users before stopping.
    [--force]              Force the server to stop even if there are pending tasks.
    [--debug]              Enable verbose log output (from ultrathon)
HELP
)"
run 0 "$help" '' '' prod stop -h
run 0 "$(printf 'start\nstop')" '' AARGVARK_COMPLETE=partial ultrathon prod st
run 0 "$(printf -- '--force\n--debug')" '' AARGVARK_COMPLETE=empty ultrathon prod stop m
run 1 '' 'Invalid value for AARGVARK_COMPLETE' AARGVARK_COMPLETE=bogus ultrathon
# on a terminal (a pty from util-linux `script`) help is styled with ANSI escapes, unless NO_COLOR is set
script -qec "wasmtime run $M prod stop -h" /dev/null >"$OUT/t"
grep -q "$(printf '\033')\[1m--force" "$OUT/t" || fail "help on a terminal is not styled"
script -qec "wasmtime run --env NO_COLOR=1 $M prod stop -h" /dev/null >"$OUT/t"
grep -q "$(printf '\033')" "$OUT/t" && fail "help is styled though NO_COLOR is set"
exit 0
