#!/bin/sh
# archive.sh ICEBLOOD PLATFORM [FOLDER]: packs that binary and its licenses for a GitHub release, into FOLDER (default dist/), as
# iceblood-VERSION-PLATFORM.tar.gz, or .zip for Windows.
set -eu
[ $# -ge 2 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
version=$("$1" --version | awk '{ print $2 }')
out=${3:-dist}
mkdir -p "$out"
out=$(cd "$out" && pwd)
files=$(mktemp -d)
trap 'rm -rf "$files"' EXIT
name=iceblood
case $2 in windows-*) name=iceblood.exe ;; esac
cp "$1" "$files/$name"
chmod 755 "$files/$name"
cp "$root/LICENSE" "$root/THIRD_PARTY_NOTICES.md" "$files/"
cd "$files"
case $2 in
  windows-*) python -m zipfile -c "iceblood-$version-$2.zip" "$name" LICENSE THIRD_PARTY_NOTICES.md ;;
  *) tar -czf "iceblood-$version-$2.tar.gz" "$name" LICENSE THIRD_PARTY_NOTICES.md ;;
esac
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  for archive in iceblood-"$version"-*; do
    printf '%s binary %s bytes, release archive %s bytes\n' "$2" "$(wc -c < "$name")" "$(wc -c < "$archive")" >> "$GITHUB_STEP_SUMMARY"
  done
fi
mv iceblood-"$version"-* "$out/"
