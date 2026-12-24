#!/bin/bash
# ib.sh BIN BUCKET args: one run over HTTPS on cores 0 to 2 (or $CORES), 4 workers unless args say otherwise
. "$(dirname "$0")/place.sh"; b=$(realpath "$1"); l=$2; shift 2
exec env -i PATH=/usr/bin AWS_ENDPOINT_URL=https://localhost:9443 AWS_CA_BUNDLE="$TLS/ca.pem" AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=y AWS_REGION=us-east-1 taskset -c "${CORES:-0-2}" "$b" --folder "s3://$l" --workers 4 "$@"
