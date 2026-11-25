#!/usr/bin/env sh
# Runs a postgres test app against a PostgreSQL server made for the run: a cluster in a temporary directory (initdb,
# superuser `at`, local connections trusted; `pwuser` with the password `secret` authenticating by cleartext
# password), listening on a Unix domain socket only; the app connects to `sock/.s.PGSQL.5432` relative to the
# cluster directory, its working directory. The app exits with its number of failed checks (`fail N` each).
# Usage: the check of postgres-test.att and postgres-uv-test.att (`at test`): $OUT/app is the app the test read from
# the build; the first argument names it in the report (postgres-test without one). Needs postgresql (initdb, pg_ctl,
# psql) on PATH.
set -eu
NAME="${1:-postgres-test}"
D="$(mktemp -d)"
trap 'pg_ctl -D "$D/data" stop -m immediate >/dev/null 2>&1 || true; rm -rf "$D"' EXIT
initdb -D "$D/data" -U at --auth=trust >"$D/initdb.log" 2>&1
{ echo "local all pwuser password"; cat "$D/data/pg_hba.conf"; } >"$D/hba" && mv "$D/hba" "$D/data/pg_hba.conf"
mkdir "$D/sock"
pg_ctl -D "$D/data" -l "$D/server.log" -o "-k $D/sock -c listen_addresses=''" -w start >/dev/null
psql -h "$D/sock" -U at -d postgres -qc "create user pwuser password 'secret'" >/dev/null
chmod +x "$OUT/app"
if ! got="$(cd "$D" && "$OUT/app")"; then
    echo "$got"; echo "FAIL $NAME: a check failed"; exit 1
fi
echo "ok: $NAME"
echo "ALL PASS"
