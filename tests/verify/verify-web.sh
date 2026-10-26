#!/usr/bin/env sh
# Builds hello-web.atz to a directory and runs its main.js under node with a stub DOM (tests/verify/web-stub.mjs): the
# <h1> must be appended with its text, and the five owned handles (window, document, h1, body, and the handle
# appendChild returns, dropped as an unused result) must be released. Both debug maps (main.js.map, main.wasm.map)
# must check against their frame sidecars (tests/verify/mapcheck.mjs).
# Usage: ecosystem/tests/verify/verify-web.sh   (the compiler is `at` on PATH, or the one `AT` names; needs node, wasm-as)
set -eu
AT="${AT:-at}"
E="$(dirname "$0")/../.."
W="$(mktemp -d)"
"$AT" build "$E/code/web/hello-web.atz" --dir "$W" >/dev/null 2>&1
got="$(node "$E/tests/verify/web-stub.mjs" "$W")"
if ! node "$E/tests/verify/mapcheck.mjs" "$W" || ! node "$E/tests/verify/mapcheck.mjs" "$W" --wasm; then
    rm -rf "$W"; echo "FAIL hello-web map check"; exit 1
fi
rm -rf "$W"
if [ "$got" != "h1:Hello world released:5" ]; then
    echo "FAIL hello-web stub run: '$got'"; exit 1
fi
echo "ok: hello-web appended h1 and released 5 handles"
echo "ALL PASS"
