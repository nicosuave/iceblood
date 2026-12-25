#!/bin/bash
# all.sh [--no-check]: builds apps/web/js/iceblood.wasm from a copy of the working tree, then runs every check of it in
# Chromium. Run it after larger changes to the engine: CI doesn't build the module. About 5 minutes on 4 cores.
# PYTHON is a Python with tests/requirements.txt. The check of the npm package needs npm. Blood 0.0.22 has to be installed beside the pinned version.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd); python=${PYTHON:-python3}
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT

# The lock file names the compiler's own release, so the build has a copy of it that fits.
(cd "$repo" && git ls-files -z --cached --others --exclude-standard | tar --null --ignore-failed-read -cf - -T -) | tar -xf - -C "$out"
(
    # The copy is compared with the repository's commit.
    export GIT_DIR=$(cd "$repo" && git rev-parse --absolute-git-dir) GIT_WORK_TREE=$out
    cd "$out"; export BLOOD_TOOLCHAIN=0.0.22
    pkg/version/stamp.sh sh -c 'blood pkg update && blood build web --emit cdylib --target wasm32-unknown-unknown -o "$1"' sh "$repo/apps/web/js/iceblood.wasm"
)
[ "${1:-}" = --no-check ] && exit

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
