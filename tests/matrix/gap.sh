#!/usr/bin/env sh
# A gap of the target acceptance matrix (docs/target-matrix.md): a check a kit can't express yet. It is a failing
# test until the kit can, so a gap is never silent.
# Usage: the check of gap_<target>_<case>.att (`at test`): gap.sh <target>_<case> <reason>
echo "gap $1: $2"
exit 1
