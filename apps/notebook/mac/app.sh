#!/bin/sh
# app.sh DIR: puts the iceblood and iceblood-notebook in DIR into "DIR/Iceblood Notebook.app", which needs no other file.
#
# The signature is ad hoc: Apple silicon runs no program without one, but macOS blocks a downloaded copy until it is notarized,
# for which packaging/notarize.sh signs it again. The hardened runtime, which
# notarization requires, is on in both, so the tests of an ad hoc build cover it.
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
cp "$here/../../../assets/icon.icns" "$here/../../../LICENSE" "$here/../../../THIRD_PARTY_NOTICES.md" "$app/Contents/Resources/"
sed "s/VERSION/$version/" "$here/Info.plist" > "$app/Contents/Info.plist"
"$here/sign.sh" "$app" -
