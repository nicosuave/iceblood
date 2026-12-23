#!/bin/bash
. "$(dirname "$0")/place.sh"
K=$(python3 -c "import base64;print(base64.b64encode(b'k'*64).decode())"); AZ="abfss://lake@devstoreaccount1.dfs.core.windows.net/new"; A="AZURE_STORAGE_ACCOUNT=devstoreaccount1"; B="AZURE_STORAGE_ENDPOINT=http://127.0.0.1:@P/az"; G="CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE=http://127.0.0.1:@P/gs"
R=$(mktemp)
{
./wcase.sh "az-key $2" "$1" $AZ $A $B AZURE_STORAGE_KEY=$K &
./wcase.sh "az-msi $2" "$1" az://lake/new2 $A $B IDENTITY_ENDPOINT=http://127.0.0.1:@P/msi IDENTITY_HEADER=hh &
./wcase.sh "gs-jwt $2" "$1" gs://lake/new $G GOOGLE_APPLICATION_CREDENTIALS=$T/sa.json &
./wcase.sh "gs-meta $2" "$1" gs://lake/new2 $G GCE_METADATA_HOST=127.0.0.1:@P &
wait
} | tee "$R"
[ "$(grep -c "8 of 8 said yes" "$R")" = 4 ] && [ "$(grep -c "| ok " "$R")" = 4 ]
