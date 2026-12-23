#!/bin/bash
# up.sh LAKEKEEPER: starts Postgres, moto as the store and Lakekeeper with an empty catalog, makes the two warehouses and
# fills them, and starts a second Lakekeeper that asks for OAuth tokens. They run until this script is interrupted.
# PGBIN is the folder of Postgres's programs.
set -e; cd "$(dirname "$0")"; . ./env.sh; LK=$(realpath "$1"); PGBIN=${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin | tail -1)}
for p in 5544 9200 8181 8199 8281; do ! (echo >"/dev/tcp/127.0.0.1/$p") 2>/dev/null || { echo "port $p is in use"; exit 1; }; done
D=$(mktemp -d); mkdir "$D/pg"; as=(); if [ "$(id -u)" = 0 ]; then chown -R postgres "$D"; as=(runuser -u postgres --); fi # Postgres won't run as root
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT; trap exit INT TERM
"${as[@]}" "$PGBIN/initdb" -D "$D/pg" -U postgres -A trust -E UTF8 --locale=C.UTF-8 >/dev/null
"${as[@]}" "$PGBIN/postgres" -D "$D/pg" -p 5544 -k "$D" >"$D/postgres.log" 2>&1 &
moto_server -p 9200 >"$D/moto.log" 2>&1 &
up(){ for _ in $(seq 100); do (echo >"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return; sleep .2; done; echo "nothing on port $1; logs are in $D"; exit 1; }
up 5544; up 9200; sleep 1; "$LK" migrate >"$D/migrate.log" 2>&1 || { tail -6 "$D/migrate.log"; exit 1; }
# moto doesn't enforce the narrowed policies that Lakekeeper's storage check tests for.
LAKEKEEPER__SKIP_STORAGE_VALIDATION=true "$LK" serve >"$D/lakekeeper.log" 2>&1 &
up 8181; curl -sSf -H 'content-type: application/json' -d '{"accept-terms-of-use": true}' http://127.0.0.1:8181/management/v1/bootstrap
python3 mkwh.py; python3 load.py strict; python3 load.py sign; python3 duck.py more
# A second one over the same catalog, which wants the tokens of oidc.py.
python3 oidc.py >"$D/oidc.log" 2>&1 & up 8199
LAKEKEEPER__LISTEN_PORT=8281 LAKEKEEPER__METRICS_PORT=9289 LAKEKEEPER__OPENID_PROVIDER_URI=http://127.0.0.1:8199 LAKEKEEPER__OPENID_AUDIENCE=lakekeeper \
  LAKEKEEPER__SKIP_STORAGE_VALIDATION=true "$LK" serve >"$D/lakekeeper-oauth.log" 2>&1 &
up 8281
curl -sSf -H 'content-type: text/plain' -d 0 http://127.0.0.1:9200/moto-api/reset-auth >/dev/null # signatures are checked from here on
echo "ready; logs are in $D"; wait
