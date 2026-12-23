#!/bin/bash
# up.sh [stop]: starts the simulated store on port 9110 with the delays of a remote one, and nginx in front of it for TLS on
# localhost:9443, both on core 3. Makes a certificate authority and a certificate for localhost on first use.
. "$(dirname "$0")/place.sh"
for p in nginx s3sim; do
  if [ -f "$TLS/$p.pid" ]; then kill "$(cat "$TLS/$p.pid")" 2>/dev/null; rm -f "${TLS:?}/${p:?}.pid"; fi
done; sleep .3
[ "$1" = stop ] && exit
if [ ! -f "$TLS/ca.pem" ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 -keyout "$TLS/ca.key" -out "$TLS/ca.pem" -subj "/CN=iceblood test CA" 2>/dev/null
  openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout "$TLS/s.key" -out "$TLS/s.csr" -subj "/CN=localhost" 2>/dev/null
  openssl x509 -req -in "$TLS/s.csr" -CA "$TLS/ca.pem" -CAkey "$TLS/ca.key" -CAcreateserial -days 365 -out "$TLS/s.pem" \
    -extfile <(echo "subjectAltName=DNS:localhost,IP:127.0.0.1") 2>/dev/null
fi
taskset -c 3 setsid nohup "${S3SIM:-s3sim}" --port 9110 "$DATA" >/dev/null 2>&1 & echo $! > "$TLS/s3sim.pid"
sed "s#@TLS#$TLS#g" "$HERE/nginx.conf" > "$TLS/nginx.conf"; sleep .4; taskset -c 3 nginx -c "$TLS/nginx.conf" || exit 1
curl -sf --noproxy '*' -X POST "http://127.0.0.1:9110/_sim/set?${NET:-latency-us=30000&jitter-us=10000&conn-mbps=90&total-mbps=600}" >/dev/null &&
curl -sf --noproxy '*' --cacert "$TLS/ca.pem" https://localhost:9443/_sim/stats
