# Sourced by the shell scripts: where the tables and the test certificates are.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); TESTS=${ICEBLOOD_TESTS:-${TMPDIR:-/tmp}/iceblood-tests}
DATA=$TESTS/buckets; TLS=$TESTS/tls; mkdir -p "$DATA" "$TLS"
