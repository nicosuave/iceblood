#!/bin/bash
# all.sh BIN: the checks against what up.sh started. Ends with an error if one fails.
cd "$(dirname "$0")"; BIN=$(realpath "$1"); bad=0; H=$(mktemp -d); trap 'rm -r "$H"' EXIT
run(){ echo "== $2"; "$@" 2>&1 | tail -4 | cut -c1-400; [ "${PIPESTATUS[0]}" = 0 ] || { echo FAILED; bad=1; }; }
U=http://127.0.0.1:8191/api/catalog S=PRINCIPAL_ROLE:ALL; export NO_PROXY=127.0.0.1,localhost AWS_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true
# As a person would use it: a secret, a catalog and a schema in init.sql.
cat >"$H/init.sql" <<SQL
CREATE SECRET (TYPE iceberg, CLIENT_ID 'root', CLIENT_SECRET getenv('POLARIS_SECRET'), OAUTH2_SCOPE '$S');
ATTACH 'lake' AS polaris (TYPE iceberg, URI '$U');
USE polaris.first;
SQL
export ICEBLOOD_INIT=$H/init.sql POLARIS_SECRET=s3cr3t
got=$("$BIN" "drop schema if exists first cascade; create schema first; create table orders (id int, total decimal(12, 2)); insert into orders values (1, 10), (2, 20);
  create table twice as select id * 2 as id from orders; select sum(total) as s, count(*) as n from orders join polaris.first.twice using (id)" 2>/dev/null | tail -1)
echo "== init.sql: $got"; [ "$got" = 20.00,1 ] || { echo FAILED; bad=1; }
unset ICEBLOOD_INIT; T=$(curl -sSf $U/v1/oauth/tokens -d grant_type=client_credentials -d client_id=root -d client_secret=s3cr3t -d scope=$S | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
MOTO=http://127.0.0.1:9210 run python3 ../lakekeeper/changes.py lake "$BIN" ICEBERG_CATALOG_URI=$U ICEBERG_CATALOG_CREDENTIAL=root:s3cr3t ICEBERG_CATALOG_SCOPE=$S "TOK=$T"
export ICEBERG_CATALOG_URI=$U ICEBERG_CATALOG_WAREHOUSE=lake ICEBERG_CATALOG_CREDENTIAL=root:s3cr3t ICEBERG_CATALOG_SCOPE=$S
"$BIN" 'drop schema if exists default cascade' >/dev/null; "$BIN" 'create schema default' >/dev/null # left by an earlier run
run python3 ../writes/dml_random.py "$BIN" 1 60 --catalog; run python3 ../writes/dml_random.py "$BIN" 2 30 --catalog --turns; run python3 ../writes/ddl_random.py "$BIN" 1 40 --catalog; run python3 ../writes/writers_race.py "$BIN" 20 --catalog
run python3 transactions_http.py "$BIN"
python3 lossy.py 8291 http://127.0.0.1:8191 0 & P=$!; sleep 1; run python3 storm.py "$BIN"; run python3 picks.py "$BIN"; kill $P
exit $bad
