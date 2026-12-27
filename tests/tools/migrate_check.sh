#!/usr/bin/env sh
# Checks a migrate test's log: `migrate_check.sh LOG EXPECTED GRAPH_GOLDEN PROVIDERS_GOLDEN`. The log's `graph.atz <json>`
# and `providers.atz <json>` lines are the generated modules, which must match the goldens (id-insensitive); the
# remaining lines must match EXPECTED.
set -eu
tmp="$OUT/migrate_check"
mkdir -p "$tmp"
grep '^graph.atz ' "$OUT/$1" | cut -c11- | zstd -q -f -o "$tmp/graph.atz"
grep '^providers.atz ' "$OUT/$1" | cut -c15- | zstd -q -f -o "$tmp/providers.atz"
grep -v '^graph.atz \|^providers.atz ' "$OUT/$1" > "$tmp/rest.txt"
"$(dirname "$0")/../../../tools/merman-tool" diff "$tmp/graph.atz" "$3" --expect-same > /dev/null
"$(dirname "$0")/../../../tools/merman-tool" diff "$tmp/providers.atz" "$4" --expect-same > /dev/null
diff "$2" "$tmp/rest.txt"
