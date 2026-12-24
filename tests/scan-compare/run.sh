#!/bin/bash
# run.sh LAKE 'GLOB': runs queries on the tables of LAKE in iceblood ($BIN) and DuckDB, and prints time and bytes read of each.
# Answers go to $OUT, which cmp.py compares. The simulated store has to be running on $PORT, serving $S3_DIR.
L=$1; P=${PORT:-9100}; here=$(cd "$(dirname "$0")" && pwd); T=${ICEBLOOD_TESTS:-${TMPDIR:-/tmp}/iceblood-tests}
S3=${S3_DIR:-$T/s3}; OUT=${OUT:-$T/scan}; BIN=$(realpath "${BIN:-./iceblood}"); mkdir -p "$OUT"; cd "$here/queries" || exit 2
export AWS_ACCESS_KEY_ID=k AWS_SECRET_ACCESS_KEY=s AWS_REGION=us-east-1 AWS_ENDPOINT_URL=http://127.0.0.1:$P NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
EXT=$(python3 -c "import glob,sys; print(glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions')[0])") || exit 2
b(){ curl -s localhost:$P/_sim/stats | grep -oE '"bytes":[0-9]*' | cut -d: -f2; }
for f in $2; do f=${f%.sql}; o=$OUT/$L.$f
curl -sf -XPOST localhost:$P/_sim/reset >/dev/null || { echo "no simulated store on port $P"; exit 2; }
timeout 60 "$BIN" --workers 4 --folder s3://lake/$L --stats --file $f.sql > $o.i 2> $o.err; rc=$?; ib=$(b)
curl -s -XPOST localhost:$P/_sim/reset >/dev/null
{ echo "SET extension_directory='$EXT'; LOAD avro; LOAD httpfs; LOAD iceberg; CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '127.0.0.1:$P', URL_STYLE 'path', USE_SSL false, REGION 'us-east-1'); SET threads=4;"
for t in lineitem orders customer part; do [ -d "$S3/lake/$L/$t" ] && echo "CREATE VIEW $t AS FROM iceberg_scan('s3://lake/$L/$t', allow_moved_paths=true);"; done; cat $f.sql; } > $o.dsql
timeout 60 "${DUCKDB:-duckdb}" -csv -noheader < $o.dsql > $o.d 2>&1; db=$(b)
echo "$L $f rc=$rc $(grep -oE 'time_us=[0-9]*' $o.err) ice=$((ib/1000))K duck=$((db/1000))K"
done
