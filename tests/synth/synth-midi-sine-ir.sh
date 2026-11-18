#!/usr/bin/env sh
# Links the LLVM IR the IR-logging variant of the synth module (synth-midi-sine-ir.atz) logs against a mock libpipewire
# (tests/tools/mock_pipewire.c) with the heap balance check's wraps and runs it (status 86: blocks left live).
# Usage: the check of synth-midi-sine-ir.att (`at test`): $OUT/synth.ll is the IR the compile logged. Needs llvm and
# clang.
set -eu
W="$OUT"
llvm-as "$W/synth.ll" -o "$W/synth.bc"
llc -O2 -relocation-model=pic -filetype=obj "$W/synth.bc" -o "$W/synth.o"
llvm-objcopy --redefine-sym main=synth_main "$W/synth.o" "$W/synth_r.o"
# the heap balance check (platform-linux-heapcheck.atz, compiled into the object): its --wrap link flags
clang -O1 "../tools/mock_pipewire.c" "$W/synth_r.o" -lm \
    -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free,--wrap=main -o "$W/synth-run"
"$W/synth-run"
