#!/usr/bin/env sh
# Builds java-jar-app-test.atz (a program over the fixture jar tests/jvm/jar-fixture.jar imported with `java.jar`)
# and inspects the fat jar: the fixture's entries ride in it verbatim (its classes, `META-INF/services/x`,
# `res/data.txt`), no directory entries, exactly one manifest (the fixture's is dropped), and the app runs under
# `java -jar` (the app bytes are the jar behind a shell stub) printing the line its body prints.
# Usage: the check of java-jar-app-test.att (`at test`): $OUT holds the files the test reads from the build.
set -eu
W="$OUT"
names="$(python3 -I -m zipfile -l "$W/app.jar" | awk 'NR > 1 { print $1 }')"
for want in META-INF/services/x res/data.txt fix/Base.class fix/Sub.class Main.class; do
    if ! printf '%s\n' "$names" | grep -qx "$want"; then
        echo "FAIL java-jar-app-test: $want is not in the jar:"; printf '%s\n' "$names"; exit 1
    fi
done
dirs="$(printf '%s\n' "$names" | grep -c '/$' || true)"
if [ "$dirs" != 0 ]; then
    echo "FAIL java-jar-app-test: $dirs directory entries:"; printf '%s\n' "$names"; exit 1
fi
manifests="$(printf '%s\n' "$names" | grep -cx 'META-INF/MANIFEST.MF' || true)"
if [ "$manifests" != 1 ]; then
    echo "FAIL java-jar-app-test: $manifests manifests:"; printf '%s\n' "$names"; exit 1
fi
got="$(sh "$W/app.jar")"
want="hi jar"
if [ "$got" != "$want" ]; then
    echo "FAIL java-jar-app-test run: '$got'"; exit 1
fi
echo "ok: java-jar-app-test fat jar entries and run"
echo "ALL PASS"
