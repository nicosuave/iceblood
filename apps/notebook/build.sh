#!/bin/sh
# build.sh OUTPUT [OPTION...]: builds the notebook's window, with options of `blood build` such as --release.
#
# The window has a workspace of its own, put together in target/notebook. Blood 0.0.19 checks all packages of
# package.lock in every build, and on Windows it can't check the UI package: its hash covers executable bits, which
# Windows doesn't have. In iceblood's own workspace that would stop every build there.
set -eu
[ $# -gt 0 ] || { echo "usage: $0 OUTPUT [OPTION...]" >&2; exit 2; }
case $1 in /*) out=$1 ;; *) out=$PWD/$1 ;; esac
shift
cd "$(dirname "$0")/../.."
into=target/notebook
mkdir -p "$into"
rm -rf "$into/apps" "$into/pkg"
mkdir -p "$into/apps/notebook" "$into/pkg"
cp apps/notebook/*.blood "$into/apps/notebook/"
for p in notebook sequence sql trace; do cp -R "pkg/$p" "$into/pkg/"; done
cp apps/notebook/workspace/workspace.blood apps/notebook/workspace/package.lock "$into/"
cd "$into"
blood pkg fetch
blood build window.main -o "$out" "$@"
