#!/bin/bash
. "$(dirname "$0")/place.sh"
K=$(python3 -c "import base64;print(base64.b64encode(b'k'*64).decode())")
AZ="abfss://lake@devstoreaccount1.dfs.core.windows.net/wh"; A="AZURE_STORAGE_ACCOUNT=devstoreaccount1 AZURE_STORAGE_ENDPOINT=http://127.0.0.1:@P/az"
D="AZURE_TENANT_ID='te n' AZURE_CLIENT_ID=cl/1 AZURE_AUTHORITY_HOST=http://127.0.0.1:@P/"
G="CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE=http://127.0.0.1:@P/gs"; C="ICEBERG_CATALOG_URI=http://127.0.0.1:@P/cat"
S="$1"; N="$2"; R=$(mktemp)
{
{ ./case.sh "azure-key $N" "$S" "$A AZURE_STORAGE_KEY=$K" "$AZ"
./case.sh "azure-secret $N" "$S" "$A $D AZURE_CLIENT_SECRET='s&c='" "$AZ"
./case.sh "azure-federated $N" "$S" "$A $D AZURE_FEDERATED_TOKEN_FILE=$T/fed" "$AZ"
./case.sh "azure-msi $N" "$S" "$A IDENTITY_ENDPOINT=http://127.0.0.1:@P/msi IDENTITY_HEADER=hh" "az://lake/wh"; } &
{ ./case.sh "gcs-metadata $N" "$S" "GCE_METADATA_HOST=127.0.0.1:@P $G" "gs://lake/wh"
./case.sh "gcs-jwt $N" "$S" "GOOGLE_APPLICATION_CREDENTIALS=$T/sa.json $G" "gs://lake/wh"
PORT=19999 ./case.sh "web $N" "$S" "" "http://127.0.0.1:19999/web/lake/web"; } &
{ ./case.sh "cat-gs $N" "$S" "$C" - gst.sql
./case.sh "cat-az $N" "$S" "$C" - azt.sql
./case.sh "cat-az-nosaid $N" "$S NOSAID=1" "$C" - azt.sql
./case.sh "cat-gs-cfg $N" "$S VEND=config" "$C" - gst.sql; } &
wait
} | tee "$R"
[ "$(grep -c "^ok " "$R")" = 11 ]
