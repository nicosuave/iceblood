#!/bin/bash
# up.sh POLARIS: starts moto as the store and Apache Polaris from its unpacked binary distribution, which keeps its catalog in memory, and
# makes a catalog called `lake`. They run until this script is interrupted. Needs Java 21.
set -e; cd "$(dirname "$0")"; P=$(realpath "$1"); D=$(mktemp -d)
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true NO_PROXY=127.0.0.1,localhost
for p in 9210 8191 8192; do ! (echo >"/dev/tcp/127.0.0.1/$p") 2>/dev/null || { echo "port $p is in use"; exit 1; }; done
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT; trap exit INT TERM
moto_server -p 9210 >"$D/moto.log" 2>&1 &
POLARIS_BOOTSTRAP_CREDENTIALS=POLARIS,root,s3cr3t POLARIS_JAVA_OPTS="-Dquarkus.http.port=8191 -Dquarkus.management.port=8192 -Xmx1g" "$P/bin/server" >"$D/polaris.log" 2>&1 &
up(){ for _ in $(seq 300); do (echo >"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return; sleep .2; done; echo "nothing on port $1; logs are in $D"; exit 1; }
up 9210; up 8191; curl -sSf -X PUT http://127.0.0.1:9210/lake >/dev/null
U=http://127.0.0.1:8191/api
T=$(curl -sSf $U/catalog/v1/oauth/tokens -d grant_type=client_credentials -d client_id=root -d client_secret=s3cr3t -d scope=PRINCIPAL_ROLE:ALL | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
say(){ curl -sSf -X "$1" -H "Authorization: Bearer $T" -H 'Content-Type: application/json' "$U/management/v1/$2" -d "$3"; }
say POST catalogs '{"catalog":{"name":"lake","type":"INTERNAL","properties":{"default-base-location":"s3://lake/polaris","polaris.config.drop-with-purge.enabled":"true"},
  "storageConfigInfo":{"storageType":"S3","allowedLocations":["s3://lake/polaris"],"roleArn":"arn:aws:iam::123456789012:role/lake","region":"us-east-1",
  "endpoint":"http://127.0.0.1:9210","stsEndpoint":"http://127.0.0.1:9210","pathStyleAccess":true}}}'
say PUT catalogs/lake/catalog-roles/catalog_admin/grants '{"grant":{"type":"catalog","privilege":"CATALOG_MANAGE_CONTENT"}}'
echo "ready; logs are in $D"; wait
