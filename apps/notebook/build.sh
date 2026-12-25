#!/bin/sh
# build.sh OUTPUT [OPTION...]: builds the notebook's window, with options of `blood build` such as --release.
#
# The window has a workspace of its own, put together in target/notebook. Blood 0.0.19 checks all packages of
# package.lock in every build, and on Windows it can't check the UI package: its hash covers executable bits, which
# Windows doesn't have. In iceblood's own workspace that would stop every build there. Blood 0.0.22 ignores those bits, so
# on Windows this needs that version, with a lock file of its own.
set -eu
[ $# -gt 0 ] || { echo "usage: $0 OUTPUT [OPTION...]" >&2; exit 2; }
case $1 in /*|?:*) out=$1 ;; *) out=$PWD/$1 ;; esac
shift
cd "$(dirname "$0")/../.."
into=target/notebook
mkdir -p "$into"
rm -rf "$into/apps" "$into/pkg"
mkdir -p "$into/apps/notebook" "$into/pkg"
cp apps/notebook/*.blood "$into/apps/notebook/"
for p in arrow json lz4 notebook sequence sql trace; do cp -R "pkg/$p" "$into/pkg/"; done
cp apps/notebook/workspace/workspace.blood apps/notebook/workspace/package.lock "$into/"
case $(uname) in
  MINGW*|MSYS*)
    cp apps/notebook/workspace/windows.lock "$into/package.lock"
    sed -i 's/toolchain: .*/toolchain: "0.0.22"/' "$into/workspace.blood"
    ;;
esac
# AppKit draws the window buttons, corners and menus of macOS 26 only for programs linked with its SDK. The oldest
# system that the window runs on stays Blood's, macOS 15.
if [ "$(uname)" = Darwin ]; then
  sdk() { DEVELOPER_DIR=$1 xcrun --sdk macosx --show-sdk-version 2>/dev/null | cut -d. -f1; }
  now=${DEVELOPER_DIR:-$(xcode-select -p)}
  if [ "$(sdk "$now")" -lt 26 ] 2>/dev/null; then
    for app in $(ls -d /Applications/Xcode*.app 2>/dev/null | sort -rV); do
      if [ "$(sdk "$app/Contents/Developer")" -ge 26 ] 2>/dev/null; then
        export DEVELOPER_DIR="$app/Contents/Developer"
        break
      fi
    done
    [ -n "${DEVELOPER_DIR:-}" ] || echo "$0: no macOS 26 SDK here, so the window gets the older look" >&2
  fi
fi
cd "$into"
blood pkg fetch
blood build window.main -o "$out" "$@"
