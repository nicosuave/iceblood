#!/bin/bash
# speed_catalog.sh S3SIM POLARIS DIR: serves DIR/lake as a store with the simulator (`blood build s3sim_app.main -o S3SIM`), and starts Apache
# Polaris, unpacked in POLARIS (see ../polaris/README.md), with a catalog `lake` in it. They run until this script is interrupted.
# For the delay and bandwidth of S3: curl -X POST 'http://127.0.0.1:9100/_sim/set?latency-us=30000&conn-mbps=90'
set -e; S=$(realpath "$1"); P=$(realpath "$2"); mkdir -p "$3/lake"; D=$(realpath "$3"); L=$(mktemp -d)
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true NO_PROXY=127.0.0.1,localhost
for p in 9100 8191 8192; do ! (echo >"/dev/tcp/127.0.0.1/$p") 2>/dev/null || { echo "port $p is in use"; exit 1; }; done
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT; trap exit INT TERM
"$S" --port 9100 "$D" >"$L/s3sim.log" 2>&1 &
POLARIS_BOOTSTRAP_CREDENTIALS=POLARIS,root,s3cr3t POLARIS_JAVA_OPTS="-Dquarkus.http.port=8191 -Dquarkus.management.port=8192 -Xmx1g" "$P/bin/server" >"$L/polaris.log" 2>&1 &
up(){ for _ in $(seq 300); do (echo >"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return; sleep .2; done; echo "nothing on port $1; logs are in $L"; exit 1; }
up 9100; up 8191; U=http://127.0.0.1:8191/api
T=$(curl -sSf $U/catalog/v1/oauth/tokens -d grant_type=client_credentials -d client_id=root -d client_secret=s3cr3t -d scope=PRINCIPAL_ROLE:ALL | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
say(){ curl -sSf -X "$1" -H "Authorization: Bearer $T" -H 'Content-Type: application/json' "$U/management/v1/$2" -d "$3"; }
# The simulator hands out no temporary keys.
say POST catalogs '{"catalog":{"name":"lake","type":"INTERNAL","properties":{"default-base-location":"s3://lake/p","polaris.config.drop-with-purge.enabled":"true"},
  "storageConfigInfo":{"storageType":"S3","allowedLocations":["s3://lake/p"],"region":"us-east-1","endpoint":"http://127.0.0.1:9100","stsUnavailable":true,"pathStyleAccess":true}}}'
say PUT catalogs/lake/catalog-roles/catalog_admin/grants '{"grant":{"type":"catalog","privilege":"CATALOG_MANAGE_CONTENT"}}'
echo "ready; logs are in $L"; wait
