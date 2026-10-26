#!/usr/bin/env sh
# Compiles the IR-logging variant of the synth module to LLVM IR (the build command writes logs to stderr), links it against a mock libpipewire, and checks its runtime behaviour.
# Usage: ecosystem/tests/verify/verify.sh <classpath-for-compilerxyz.main.langhelp.Main> [workdir]
set -eu
CP="$1"; W="${2:-$(mktemp -d)}"; H="$(dirname "$0")"
# The build command's stderr carries compile logs around the IR log: keep only the IR.
java -cp "$CP" compilerxyz.main.langhelp.Main build ecosystem/code/synth/synth-midi-sine-ir.atz 2>&1 >/dev/null \
    | grep -v '^compile \|^pull \|^dirty\|^cache' | sed 's/^log .*(import state [0-9]*): //' > "$W/synth.ll"
llvm-as "$W/synth.ll" -o "$W/synth.bc"
llc -O2 -filetype=obj "$W/synth.bc" -o "$W/synth.o"
llvm-objcopy --redefine-sym main=synth_main "$W/synth.o" "$W/synth_r.o"
clang -O1 "$H/mock_pipewire.c" "$W/synth_r.o" -lm -o "$W/synth-run"
"$W/synth-run"
