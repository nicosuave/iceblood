#!/bin/bash
# build.sh DIR: puts the notebook for browsers into DIR, as static files for any web server: the page, the window and the engine as
# WebAssembly modules, and a notebook that queries a public Iceberg table. Nothing of it belongs in the repository.
#
# Blood 0.0.22 has to be installed beside the pinned version, which can't build either module.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 DIR" >&2; exit 2; }
repo=$(cd "$(dirname "$0")/../../.." && pwd); web=$repo/apps/notebook/web
mkdir -p "$1"; out=$(cd "$1" && pwd)
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT

"$repo/tests/wasm/all.sh" --no-check

# The window has a workspace of its own, as in ../build.sh. The lock file names the compiler's release, so it is made anew.
mkdir -p "$work/window/apps/notebook" "$work/window/pkg"
cp "$repo"/apps/notebook/*.blood "$work/window/apps/notebook/"
cp "$web"/*.blood "$work/window/apps/notebook/"   # with a package.blood of its own
for p in arrow json lz4 notebook sequence sql trace; do cp -R "$repo/pkg/$p" "$work/window/pkg/"; done
sed 's/toolchain: .*/toolchain: "0.0.22"/' "$repo/apps/notebook/workspace/workspace.blood" > "$work/window/workspace.blood"
(
  cd "$work/window"; export BLOOD_TOOLCHAIN=0.0.22
  blood pkg update
  blood build apps/notebook --release --emit cdylib --target wasm32-unknown-unknown -o "$work/window.wasm"
)

cp "$web"/js/* "$repo"/apps/web/js/{errors,host,session}.js "$web/nyc taxi.sql" "$web/sample.json" "$out/"
mv "$repo/apps/web/js/iceblood.wasm" "$work/window.wasm" "$out/"
chmod 644 "$out"/*
