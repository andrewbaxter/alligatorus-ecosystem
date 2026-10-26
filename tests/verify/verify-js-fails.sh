#!/usr/bin/env sh
# Builds each js-fail-<case>.atz, which must fail with its static error: an undeclared member, a wrong argument
# type, a union whose members share a runtime tag, a non-bool condition, a global declared without a type, a `throw`
# in code declaring no exception type.
# Usage: ecosystem/tests/verify/verify-js-fails.sh   (the compiler is `at` on PATH, or the one `AT` names)
set -u
AT="${AT:-at}"
E="$(dirname "$0")/../.."
fail=0
check() {
    W="$(mktemp -d)"
    out="$("$AT" build "$E/code/javascript/js-fail-$1.atz" --dir "$W" 2>&1)"
    rc=$?
    rm -rf "$W"
    if [ "$rc" -eq 0 ]; then
        echo "FAIL js-fail-$1 built"; fail=1
    elif ! printf '%s' "$out" | grep -qF "$2"; then
        echo "FAIL js-fail-$1: no '$2' in: $out"; fail=1
    else
        echo "ok: js-fail-$1"
    fi
}
check member "Point has no member z"
check arg "source number cannot convert to dest string"
check union "js union members cannot be told apart: two have the runtime tag number"
check cond "source number cannot convert to dest bool"
check untyped "js definition takes exactly the fields name, ty"
check throw "js throw: the enclosing function declares no exception type"
[ "$fail" -eq 0 ] || exit 1
echo "ALL PASS"
