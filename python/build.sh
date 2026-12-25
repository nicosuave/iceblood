#!/bin/sh
# build.sh ICEBLOOD [FOLDER]: builds a wheel with that binary in it, into FOLDER (default dist/). Needs pip.
#
#   pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
#   python/build.sh ./iceblood && pip install dist/iceblood-*.whl
set -eu
[ $# -gt 0 ] || { sed -n '2,5s/^# \{0,1\}//p' "$0" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
out=${2:-dist}
test -f "$1" || { echo "there is no $1" >&2; exit 1; }
# Licenses of what the binary contains have to come with it. They are at the root of the repository.
trap 'rm -f "$here/LICENSE" "$here/THIRD_PARTY_NOTICES.md"' EXIT
cp "$here/../LICENSE" "$here/../THIRD_PARTY_NOTICES.md" "$here/"
chmod +x "$1"
# pip builds in the package's folder, where a relative path would mean something else.
ICEBLOOD_BINARY=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
export ICEBLOOD_BINARY
"${PYTHON:-python3}" -m pip wheel -q --no-deps -w "$out" "$here"
