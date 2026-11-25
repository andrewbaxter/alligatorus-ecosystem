#!/usr/bin/env sh
# Rebuilds tests/jvm/jar-fixture.jar from these sources: `sh tests/jvm/jar-fixture/make.sh` (javac and jar on PATH;
# the jar tool deflates the entries and adds its own manifest and directory entries).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out="${TMPDIR:-/tmp}/jar-fixture-classes"
rm -rf "$out"
mkdir -p "$out"
javac -d "$out" "$here"/fix/*.java
jar --create --file "$here/../jar-fixture.jar" -C "$out" fix -C "$here/res" META-INF/services/x -C "$here/res" res/data.txt
