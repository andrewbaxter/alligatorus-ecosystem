#!/usr/bin/env sh
# Checks the IR llvm_atomic_test_ir.atz logs ($OUT/app.ll): llvm-as accepts it, and each atomic form `llvm.atomic_function`
# renders is in it with its ordering and alignment.
set -eu
W="$OUT"
if ! llvm-as "$W/app.ll" -o "$W/app.bc" 2>"$W/as.err"; then
    cat "$W/as.err"; echo "FAIL: llvm-as rejected the module"; exit 1
fi
for form in \
    ' = atomicrmw add ptr .*, i32 1 seq_cst, align 4, !dbg' \
    ' = cmpxchg ptr .*, i32 1000, i32 7 seq_cst monotonic, align 4, !dbg' \
    ' = extractvalue { i32, i1 } ' \
    '^  store atomic i32 11, ptr .* release, align 4, !dbg' \
    '^  fence seq_cst, !dbg' \
    ' = load atomic i32, ptr .* acquire, align 4, !dbg'; do
    if ! grep -qE -- "$form" "$W/app.ll"; then
        echo "FAIL: no line matching $form"; exit 1
    fi
done
echo "ALL PASS"
