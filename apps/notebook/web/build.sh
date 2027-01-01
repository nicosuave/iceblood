#!/bin/bash
# build.sh DIR: puts the notebook for browsers into DIR, as static files for any web server: the page, the window and the engine as
# WebAssembly modules, and notebooks that query public Iceberg tables. Needs the network, for the tables' metadata. Nothing of it belongs in the repository.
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

cp "$web"/js/* "$repo"/apps/web/js/{errors,host,session}.js "$web/sample.json" "$out/"
gzip -9nc "$ICEBLOOD_WASM" > "$out/iceblood.wasm.gz"   # engine.js unpacks it
rm -f "$out/iceblood.wasm"
mv "$work/window.wasm" "$out/"

# catalog.json: what a REST catalog answers for each public table, so that the page needs no catalog and a query doesn't wait for metadata.
# A location ends in SCHEMA/TABLE/ID/metadata/FILE or SCHEMA/TABLE/metadata/FILE.
schema=; end=
{
  printf '{'
  grep -o 'gs://[^"]*' "$repo/packaging/cloudflare/src/tables.json" | while read -r at; do
    path=${at#gs://*/}; s=${path%%/*}; path=${path#*/}
    [ "$s" = "$schema" ] && printf ',' || printf '%s"%s":{' "$end" "$s"
    schema=$s; end='},'
    printf '"%s":{"metadata-location":"%s","config":{},"metadata":' "${path%%/*}" "$at"
    curl -fsS --retry 5 "https://storage.googleapis.com/${at#gs://}"
    printf '}'
  done
  printf '}}'
} > "$out/catalog.json"

# notebooks.json, the list to choose from, and a page for each notebook, as crawlers read a page's title but not what is behind a #. The first
# notebook has the page that is there already. A notebook starts with a title and a paragraph in Markdown.
first=$(sed -n 's/.*"notebook": "\(.*\)".*/\1/p' "$web/sample.json")
html() { sed 's/&/\&amp;/g; s/</\&lt;/g; s/"/\&quot;/g' <<< "$1"; }
replacement() { sed 's/[\\&|]/\\&/g' <<< "$1"; }
json() { sed 's/[\\"]/\\&/g' <<< "$1"; }
page() {
  local file=$1 name slug title whole about t d
  name=$(basename "$file" .sql)
  slug=$(tr -d "'" <<< "$name" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]\{1,\}/-/g; s/^-//; s/-$//')
  title=$(sed -n 's/^# //p;/^# /q' "$file")
  about=$(sed -n '4p' "$file" | sed 's/\*\*//g; s/`//g; s/\[\([^]]*\)\]([^)]*)/\1/g')
  if [ "$name.sql" = "$first" ]; then slug=; else
    t=$(replacement "$(html "$title")"); d=$(replacement "$(html "$about")")
    mkdir -p "$out/$slug"
    cp "$file" "$out/$slug/notebook.sql"   # Cloudflare redirects an address with a comma or an apostrophe to itself, forever
    sed -e "s|<title>.*</title>|<title>$t · iceblood</title>|" \
      -e "s|\(<meta name=\"description\" content=\"\)[^\"]*|\1$d|" -e "s|\(<meta property=\"og:title\" content=\"\)[^\"]*|\1$t|" \
      -e "s|\(<meta property=\"og:description\" content=\"\)[^\"]*|\1$d|" -e "s|https://iceblood.org/demo/|&$slug/|g" \
      -e 's|src="./window.js"|src="../window.js"|' "$web/js/index.html" > "$out/$slug/index.html"
  fi
  whole="$title · iceblood"   # the title of the page
  [ -n "$slug" ] || whole=$(sed -n 's/.*<title>\(.*\)<\/title>.*/\1/p' "$web/js/index.html")
  printf '{"slug":"%s","title":"%s","page":"%s","file":"%s","description":"%s"}' "$slug" "$(json "$title")" "$(json "$whole")" "$(json "$name.sql")" "$(json "$about")"
}
{
  cp "$web/notebooks/$first" "$out/"
  printf '['; page "$web/notebooks/$first"
  for file in "$web"/notebooks/*.sql; do
    [ "$(basename "$file")" = "$first" ] || { printf ',\n'; page "$file"; }
  done
  printf ']\n'
} > "$out/notebooks.json"
find "$out" -type f -exec chmod 644 {} +
