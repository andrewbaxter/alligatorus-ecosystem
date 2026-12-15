#!/usr/bin/env sh
# Builds js_data_test.atz to a directory and runs its main.js under node: the typed js target's arrays, objects,
# methods, unions, an anonymous record (js.record) and a variable named by module.fresh() must print the expected lines, and its source map must check against its frame sidecar
# (tests/tools/map_check.mjs).
# Usage: the check of js_data_test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
got="$(node "$W/main.js")"
if ! node "../tools/map_check.mjs" "$W"; then
    echo "FAIL js_data_test map check"; exit 1
fi
want="len 4
sum 10
elem 2
set 9
point 3
json {\"x\":1,\"y\":2,\"next\":null}
q.next 1
p.next none
map a 5
map zz missing
size 1
u8 7
u8 len 3
expr 5
record 5r
fresh 6"
if [ "$got" != "$want" ]; then
    echo "FAIL js_data_test run: '$got'"; exit 1
fi
echo "ok: js_data_test arrays, objects, methods, unions, records and fresh names"
echo "ALL PASS"
