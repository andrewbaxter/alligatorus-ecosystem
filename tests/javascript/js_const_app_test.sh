#!/usr/bin/env sh
# Builds js_const_app_test.atz, which imports js_const_test.atz's data dependencies (a Uint8Array and an Int32Array)
# and the function dependencies reading them, and runs its main.js under node: every element reads back, and each
# array is one module constant however many functions (and the app's own body) use it.
# Usage: the check of js_const_app_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
want="byte 0 1
byte 1 2
byte 2 250
bytes len 3
int 0 -5
int 1 70000
int 2 2147483647
int 3 -2147483648
ints len 4
ints[1] 70000"
if [ "$got" != "$want" ]; then
    echo "FAIL js_const_app_test run: '$got'"; exit 1
fi
u8="$(grep -c '^const bytes\$[A-Za-z0-9_$]* = new Uint8Array(\[1,2,250\]);$' "$W/main.js" || true)"
i32="$(grep -c '^const ints\$[A-Za-z0-9_$]* = new Int32Array(\[-5,70000,2147483647,-2147483648\]);$' "$W/main.js" || true)"
if [ "$u8" != 1 ] || [ "$i32" != 1 ]; then
    echo "FAIL js_const_app_test constants: Uint8Array $u8, Int32Array $i32 definitions"; exit 1
fi
echo "ok: js_const_app_test data dependencies, one constant each"
echo "ALL PASS"
