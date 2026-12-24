#!/usr/bin/env sh
# Checks a migrate test's log: `migrate_check.sh LOG EXPECTED GOLDEN`. The log's `graph.atz <json>` line is the
# generated module, which must match GOLDEN (id-insensitive); the remaining lines must match EXPECTED.
set -eu
tmp="$OUT/migrate_check"
mkdir -p "$tmp"
grep '^graph.atz ' "$OUT/$1" | cut -c11- | zstd -q -f -o "$tmp/graph.atz"
grep -v '^graph.atz ' "$OUT/$1" > "$tmp/rest.txt"
"$(dirname "$0")/../../../tools/merman-tool" diff "$tmp/graph.atz" "$3" --expect-same > /dev/null
diff "$2" "$tmp/rest.txt"
