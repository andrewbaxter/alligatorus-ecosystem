#!/usr/bin/env sh
# Checks the IR llvm_strict_ref_test_ir.atz logs: each function dependency taken as a value is defined once, the
# strict one (`func_dep_strict`) `strictfp` with a constrained division, the plain one (`func_dep`) neither.
# Usage: the check of llvm_strict_ref_test_ir_<triple>.att (`at test`): $OUT/app.ll is the IR the compile logged.
set -eu
W="$OUT"
strict="$(grep -cE '^define internal double @strict_half[^(]*\(.*\) nounwind strictfp ' "$W/app.ll" || true)"
plain="$(grep -cE '^define internal double @plain_half[^(]*\(.*\) nounwind !dbg ' "$W/app.ll" || true)"
if [ "$strict" != 1 ] || [ "$plain" != 1 ]; then
    grep '^define' "$W/app.ll"; echo "FAIL: definitions strict $strict, plain $plain"; exit 1
fi
cdiv="$(grep -c 'call double @llvm.experimental.constrained.fdiv' "$W/app.ll" || true)"
if [ "$cdiv" != 1 ]; then
    echo "FAIL: $cdiv constrained divisions (want the strict function's one)"; exit 1
fi
echo "ok: strict function dependency reference defined strictfp"
echo "ALL PASS"
