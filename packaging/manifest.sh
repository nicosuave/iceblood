#!/bin/bash
# manifest.sh ICEBLOOD.EXE: puts packaging/iceblood.manifest into the program, which has Windows give it a segment heap. The NT heap, the default,
# decommits freed blocks right away, so that each query faults its memory in again. Needs mt.exe of the Windows SDK. Does nothing on other systems.
set -euo pipefail
[ $# -eq 1 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ;; *) exit 0 ;; esac
mt=$(ls -d "/c/Program Files (x86)/Windows Kits/10/bin/"*/x64/mt.exe | sort -V | tail -1)
here=$(cd "$(dirname "$0")" && pwd)
MSYS_NO_PATHCONV=1 "$mt" -nologo -manifest "$(cygpath -w "$here/iceblood.manifest")" "-outputresource:$(cygpath -w "$1");1"
