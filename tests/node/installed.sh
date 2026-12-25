#!/bin/bash
# installed.sh ICEBLOOD [FOLDER]: packs the Node package with that binary into FOLDER (default dist/), installs it into a new folder, and checks it there,
# types included.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${2:-dist}
node "$here/../../node/build.mjs" "$1" "$out"
out=$(cd "$out" && pwd)
app=$(mktemp -d)
trap 'cd / && rm -rf "$app" || true' EXIT
cd "$app"
echo '{"type":"module","private":true}' > package.json
# Relative, since npm on Windows takes no path of Git Bash.
cp "$out"/iceblood*.tgz .
npm install --silent --no-audit --no-fund ./iceblood*.tgz typescript@5 @types/node@22
cp "$here/types.ts" .
npx tsc --noEmit --strict --module nodenext --target es2022 --lib es2023,esnext.disposable,dom --types node types.ts
node "$here/check.mjs" --installed
