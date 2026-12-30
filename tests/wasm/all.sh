#!/bin/bash
# all.sh [--no-check]: builds apps/web/js/iceblood.wasm and optionally tests it in Chromium.
# PYTHON is a Python with tests/requirements.txt. The package check needs npm.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd); python=${PYTHON:-python3}
(
    cd "$repo"
    blood pkg fetch
    BLOOD_WASM_LD=$here/wasm-ld.sh pkg/version/stamp.sh blood build web --emit cdylib --target wasm32-unknown-unknown -o apps/web/js/iceblood.wasm
)
[ "${1:-}" = --no-check ] && exit 0

out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
wasm=$repo/apps/web/js/iceblood.wasm; sets=$("$python" -c "import sys; sys.path.insert(0,'$here/../sql-compare'); import place; print(place.TESTS)")/wasm/queries
for s in h1 ds1; do [ -n "$(ls "$sets/$s" 2>/dev/null)" ] || "$python" "$here/make.py" $s; done
node "$repo/wasm/build.mjs" "$wasm" "$out/npm" > /dev/null
"$python" "$here/package.py" "$out"/npm/*.tgz > "$out/package" 2>&1 & d=$!
"$python" "$here/features.py" "$wasm" h1 > "$out/features" 2>&1 & a=$!
"$python" "$here/run.py" "$wasm" h1 --check > "$out/h1" 2>&1 & b=$!
"$python" "$here/run.py" "$wasm" ds1 --check --runs 1 > "$out/ds1" 2>&1 & c=$!
bad=0; for p in $a $b $c $d; do wait $p || bad=1; done
grep -hE '^BAD|DIFFERENT|FAILED|Error' "$out/features" "$out/package" "$out/h1" "$out/ds1" || true
tail -qn1 "$out/features" "$out/package" "$out/h1" "$out/ds1"
exit $bad
