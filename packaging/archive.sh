#!/bin/sh
# archive.sh ICEBLOOD DRIVER PLATFORM [FOLDER]: packs that binary, the ADBC driver and their licenses for a GitHub release, into
# FOLDER (default dist/), as iceblood-VERSION-PLATFORM.tar.gz, or .zip for Windows.
set -eu
[ $# -ge 3 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
version=$("$1" --version | awk '{ print $2 }')
out=${4:-dist}
mkdir -p "$out"
out=$(cd "$out" && pwd)
files=$(mktemp -d)
trap 'rm -rf "$files"' EXIT
name=iceblood
driver=libadbc_driver_iceblood.so
case $3 in
  windows-*) name=iceblood.exe driver=adbc_driver_iceblood.dll ;;
  macos-*) driver=libadbc_driver_iceblood.dylib ;;
esac
cp "$1" "$files/$name"
cp "$2" "$files/$driver"
chmod 755 "$files/$name" "$files/$driver"
cp "$root/LICENSE" "$root/THIRD_PARTY_NOTICES.md" "$files/"
cd "$files"
case $3 in
  windows-*) python -m zipfile -c "iceblood-$version-$3.zip" "$name" "$driver" LICENSE THIRD_PARTY_NOTICES.md ;;
  *) tar -czf "iceblood-$version-$3.tar.gz" "$name" "$driver" LICENSE THIRD_PARTY_NOTICES.md ;;
esac
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  for archive in iceblood-"$version"-*; do
    printf '%s binary %s bytes, ADBC driver %s bytes, release archive %s bytes\n' \
      "$3" "$(wc -c < "$name")" "$(wc -c < "$driver")" "$(wc -c < "$archive")" >> "$GITHUB_STEP_SUMMARY"
  done
fi
mv iceblood-"$version"-* "$out/"
