#!/bin/bash
# all.sh BIN: every check against what up.sh started. Ends with an error if one fails.
cd "$(dirname "$0")"; . ./env.sh; BIN=$(realpath "$1"); bad=0; U=http://127.0.0.1:8181/catalog
run(){ echo "== $*"; "$@" 2>&1 | tail -4 | cut -c1-400; [ "${PIPESTATUS[0]}" = 0 ] || { echo FAILED; bad=1; }; }
token=$(curl -sSf -d grant_type=client_credentials -d client_id=ice --data-urlencode 'client_secret=blood&=:1' http://127.0.0.1:8199/token | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
oauth=(ICEBERG_CATALOG_URI=http://127.0.0.1:8281/catalog ICEBERG_CATALOG_OAUTH2_SERVER_URI=http://127.0.0.1:8199/token 'ICEBERG_CATALOG_CREDENTIAL=ice:blood&=:1' "TOK=$token")
for w in strict sign; do run python3 cmp.py $w "$BIN"; run python3 changes.py $w "$BIN"; done
run python3 cmp.py strict "$BIN" "${oauth[@]}"; run python3 changes.py strict "$BIN" "${oauth[@]}"
for w in strict sign; do
  export ICEBERG_CATALOG_URI=$U ICEBERG_CATALOG_WAREHOUSE=$w; "$BIN" 'drop schema if exists default cascade' >/dev/null; "$BIN" 'create schema default' >/dev/null # left by an earlier run
  run python3 ../writes/dml_random.py "$BIN" 1 120 --catalog; run python3 ../writes/ddl_random.py "$BIN" 1 60 --catalog; run python3 ../writes/writers_race.py "$BIN" 20 --catalog
done
exit $bad
