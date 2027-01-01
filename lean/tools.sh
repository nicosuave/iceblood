#!/usr/bin/env bash
# Builds what check.sh needs into DIR: emit/bloath, which exports BIR, and bir-translate. Needs Blood, git and elan.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "${1:?usage: tools.sh DIR}"
out=$(cd "$1" && pwd)
source=$(mktemp -d)
trap 'rm -rf "$source"' EXIT

git -C "$source" init -q
git -C "$source" fetch -q --depth 1 https://github.com/komplexkonjugat/bloath.git 8f5e66322d17906077e0295b749d23b1b0b31bea
git -C "$source" checkout -q FETCH_HEAD
git -C "$source" apply "$here/export/bloath-emit.patch"

cp "$here"/translate/*.lean "$source/lean/"
printf '\n[[lean_exe]]\nname = "bir-%s"\nroot = "%s"\n' dump Dump translate Translate >> "$source/lean/lakefile.toml"
(cd "$source/lean" && lake build bir-dump bir-translate && cp .lake/build/bin/bir-{dump,translate} "$out/") & lean=$!

# Its build fetches the source of Blood's compiler, which Bloath is linked with.
(cd "$source" && blood run integration/build.blood -- --release)
rm -rf "$out/emit" && mkdir "$out/emit"
cp -R "$source"/build/bin/{bloath,std-store-oath,std-store.current} "$out/emit/"
wait "$lean"
