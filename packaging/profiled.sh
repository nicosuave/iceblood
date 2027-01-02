#!/bin/bash
# profiled.sh ICEBLOOD: builds the command that a release ships into ICEBLOOD, optimized for what train.py runs. That takes two builds and the
# training in between. Needs llvm-profdata and libclang-rt of the same version as clang, and a python3 with duckdb. ICEBLOOD_SYMBOLS=1 keeps symbols.
set -euo pipefail
[ $# -eq 1 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/iceblood-profile-XXXXXX")
trap 'rm -rf "$work"' EXIT
exe= python=python3
case "$(uname -s)" in MINGW*|MSYS*) exe=.exe python=python work=$(cygpath -m "$work") ;; esac
"$root/pkg/version/stamp.sh" blood build iceblood.main --release --pgo "generate=$work/counts" -o "$work/iceblood$exe"
LLVM_PROFILE_FILE="$work/counts/%8m.profraw" $python "$root/packaging/train.py" "$work/iceblood$exe" > "$work/said" 2>&1 || { tail -30 "$work/said" >&2; exit 1; }
grep -v '^time_us' "$work/said"
# Sparse: what the training never ran is left out and compiled as without a profile, rather than for size. Zstandard's loop over sequences
# is left out too: it is written to have no branches, and with a profile it takes 1.7 times as long.
loop='zstd\.run_fast'
llvm-profdata merge --sparse -o "$work/all.profdata" "$work"/counts/*.profraw
[ "$(llvm-profdata show --all-functions "$work/all.profdata" | grep -c "$loop")" -gt 0 ] || { echo "no function matches $loop: was it renamed?" >&2; exit 1; }
llvm-profdata merge --sparse --no-function="$loop" -o "$work/merged.profdata" "$work/all.profdata"
"$root/pkg/version/stamp.sh" blood build iceblood.main --release --pgo "use=$work/merged.profdata" ${ICEBLOOD_SYMBOLS:+--symbols} -o "$1"
