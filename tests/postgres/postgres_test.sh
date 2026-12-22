#!/usr/bin/env sh
# Runs a postgres test app against a PostgreSQL server made for the run: a cluster in a temporary directory (initdb,
# superuser `at`, local connections trusted; `pwuser` with the password `secret` authenticating by cleartext
# password), listening on a Unix domain socket only; the app connects to `sock/.s.PGSQL.5432` relative to the
# cluster directory, its working directory. The app exits with its number of failed checks (`fail N` each).
# Usage: the check of postgres_test.att and postgres_uv_test.att (`at test`): $OUT/app is the app the test read from
# the build; the first argument names it in the report (postgres_test without one). Needs postgresql (initdb, pg_ctl,
# psql) on PATH.
set -eu
NAME="${1:-postgres-test}"
DIRECTORY="$(mktemp -d)"
trap 'pg_ctl -D "$DIRECTORY/data" stop -m immediate >/dev/null 2>&1 || true; rm -rf "$DIRECTORY"' EXIT
initdb -D "$DIRECTORY/data" -U at --auth=trust >"$DIRECTORY/initdb.log" 2>&1
{ echo "local all pwuser password"; cat "$DIRECTORY/data/pg_hba.conf"; } >"$DIRECTORY/hba" && mv "$DIRECTORY/hba" "$DIRECTORY/data/pg_hba.conf"
mkdir "$DIRECTORY/sock"
pg_ctl -D "$DIRECTORY/data" -l "$DIRECTORY/server.log" -o "-k $DIRECTORY/sock -c listen_addresses=''" -w start >/dev/null
psql -h "$DIRECTORY/sock" -U at -d postgres -qc "create user pwuser password 'secret'" >/dev/null
chmod +x "$OUT/app"
if ! got="$(cd "$DIRECTORY" && "$OUT/app")"; then
    echo "$got"; echo "FAIL $NAME: a check failed"; exit 1
fi
echo "ok: $NAME"
echo "ALL PASS"
