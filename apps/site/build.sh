#!/bin/sh
# build.sh [OUTPUT]: renders README.md and docs/ to a static site in OUTPUT, by default target/site/out.
# build.sh --test: runs the generator's tests.
#
# The generator has a workspace of its own, put together in target/site, like the notebook's window: its Markdown, Mermaid
# and highlighting packages stay out of package.lock, which every build of iceblood checks.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
into=target/site
mkdir -p "$into/apps/site"
rm -f "$into"/apps/site/*.blood
cp apps/site/*.blood "$into/apps/site/"
cp apps/site/workspace/workspace.blood apps/site/workspace/package.lock "$into/"
case ${1:-} in /*) out=$1 ;; "") out=$root/$into/out ;; *) out=$root/$1 ;; esac
cd "$into"
blood pkg fetch
if [ "${1:-}" = --test ]; then exec blood test; fi
blood build site.main -o site
cd "$root"
"$into/site" "$out"
