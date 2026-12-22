#!/usr/bin/env sh
# Rebuilds tests/jvm/jar_fixture.jar from these sources: `sh tests/jvm/jar_fixture/make.sh` (javac and jar on PATH;
# the jar tool deflates the entries and adds its own manifest and directory entries).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out="${TMPDIR:-/tmp}/jar-fixture-classes"
rm -rf "$out"
mkdir -p "$out"
javac -d "$out" "$here"/fixture/*.java
jar --create --file "$here/../jar_fixture.jar" -C "$out" fixture -C "$here/resources" \
    META-INF/services/fixture.Greeter -C "$here/resources" resources/data.txt
