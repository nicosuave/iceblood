#!/bin/sh
# app.sh DIR: puts the iceblood and iceblood-notebook in DIR into "DIR/Iceblood Notebook.app", which needs no other file.
#
# The signature is ad hoc: Apple silicon runs no program without one, but macOS still asks before the first start of a
# downloaded copy, because Apple hasn't notarized it.
set -eu
[ $# -eq 1 ] || { echo "usage: $0 DIR" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
app="$1/Iceblood Notebook.app"
version=$(sed -n 's/^pub const NUMBER: str = "\(.*\)"$/\1/p' "$here/../../../pkg/version/version.blood")
[ -n "$version" ] || { echo "$0: no version in pkg/version/version.blood" >&2; exit 1; }
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$1/iceblood" "$1/iceblood-notebook" "$app/Contents/MacOS/"
chmod 755 "$app/Contents/MacOS/"*
cp "$here/../../../assets/icon.icns" "$app/Contents/Resources/"
sed "s/VERSION/$version/" "$here/Info.plist" > "$app/Contents/Info.plist"
codesign --force --sign - --identifier io.github.nicosuave.iceblood "$app/Contents/MacOS/iceblood"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
