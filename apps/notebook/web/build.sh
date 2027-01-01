#!/bin/bash
# build.sh DIR: puts the notebook for browsers into DIR, as static files for any web server: the page, the window and the engine as
# WebAssembly modules, and a notebook that queries a public Iceberg table. Nothing of it belongs in the repository.
# Set ICEBLOOD_WASM to reuse an engine module from tests/wasm/all.sh.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 DIR" >&2; exit 2; }
repo=$(cd "$(dirname "$0")/../../.." && pwd); web=$repo/apps/notebook/web
mkdir -p "$1"; out=$(cd "$1" && pwd)
if [ -z "${ICEBLOOD_WASM:-}" ]; then
  "$repo/tests/wasm/all.sh" --no-check
  ICEBLOOD_WASM="$repo/apps/web/js/iceblood.wasm"
fi

# The browser and desktop windows have the same dependencies. Use a separate workspace for the browser entry point.
work=$repo/target/notebook-web
rm -rf "$work/window/apps" "$work/window/pkg"
mkdir -p "$work/window/apps/notebook" "$work/window/pkg"
cp "$repo"/apps/notebook/*.blood "$work/window/apps/notebook/"
cp "$web"/*.blood "$work/window/apps/notebook/"   # with a package.blood of its own
for p in arrow json lz4 notebook sequence sql trace; do cp -R "$repo/pkg/$p" "$work/window/pkg/"; done
cp "$repo"/apps/notebook/workspace/{workspace.blood,package.lock} "$work/window/"
(
  cd "$work/window"
  unset BLOOD_DB
  blood pkg fetch
  blood build apps/notebook --release --emit cdylib --target wasm32-unknown-unknown -o "$work/window.wasm"
)

cp "$web"/js/* "$repo"/apps/web/js/{errors,host,session}.js "$web/nyc taxi.sql" "$web/sample.json" "$out/"
gzip -9nc "$ICEBLOOD_WASM" > "$out/iceblood.wasm.gz"   # engine.js unpacks it
rm -f "$out/iceblood.wasm"
mv "$work/window.wasm" "$out/"
chmod 644 "$out"/*
