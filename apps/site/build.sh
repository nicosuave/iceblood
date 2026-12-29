#!/bin/sh
# build.sh [--clean] [--demo DIR] [OUTPUT]: renders the site to OUTPUT, by default target/site/out.
#   --clean     links without .html, for iceblood.org. Without it the pages also work opened as files
#   --demo DIR  copies DIR, static files with an index.html, to demo/ and links to it
# build.sh --test: runs the generator's tests.
#
# The generator has a workspace of its own, put together in target/site, like the notebook's window: its Markdown, Mermaid
# and highlighting packages stay out of package.lock, which every build of iceblood checks.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
into=target/site
test= clean= demo= out=$root/$into/out
while [ $# -gt 0 ]; do
    case $1 in
        --test) test=yes ;;
        --clean) clean=--clean ;;
        --demo) demo=$2; shift ;;
        /*) out=$1 ;;
        *) out=$root/$1 ;;
    esac
    shift
done
if [ -n "$demo" ] && [ ! -f "$demo/index.html" ]; then echo "build.sh: $demo has no index.html" >&2; exit 1; fi
if [ -n "$clean" ] && ! grep -qx "checked $(date -u +%Y-%m-%d)" apps/site/versions.txt; then
    echo "build.sh: look up the newest release of every engine and correct apps/site/versions.txt, then set its date to today" >&2
    exit 1
fi
mkdir -p "$into/apps/site"
rm -f "$into"/apps/site/*.blood
cp apps/site/*.blood "$into/apps/site/"
cp apps/site/workspace/workspace.blood apps/site/workspace/package.lock "$into/"
cd "$into"
unset BLOOD_DB  # The engine and the site generator have separate stores.
blood pkg fetch
if [ -n "$test" ]; then exec blood test; fi
blood build site.main -o site
cd "$root"
"$into/site" "$out" $clean ${demo:+--demo}
cp assets/icon-128.png assets/icon-512.png apps/site/static/og.png apps/site/static/og-demo.png apps/site/static/notebook-light.png apps/site/static/notebook-dark.png apps/site/static/_headers "$out/"
rm -rf "$out/demo"
if [ -n "$demo" ]; then cp -R "$demo" "$out/demo"; fi
