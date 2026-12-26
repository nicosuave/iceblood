#!/usr/bin/env bash
# resumes.sh OUT LIMIT [ROWS]: builds iceblood for resumes.py. Joins hand their pairs on, share them among workers and put them aside after LIMIT of them, 1 to 3, and
# a batch has ROWS rows, a multiple of 64 (4096 by default). Works on a copy of the checkout, uncommitted changes included.
set -euo pipefail
out=$(realpath -m "$1") limit=$2 rows=${3:-4096}
from=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
copy=$(mktemp -d)
trap 'rm -rf "${copy:?}"' EXIT
git -C "$from" ls-files -z --cached --others --exclude-standard | (cd "$from" && tar --null --files-from=- --create --ignore-failed-read 2>/dev/null) | tar --extract --directory "$copy"
cd "$copy"
sed -i "s/^\(priv const \(HEAVY_PAIRS\|SHARED_PAIRS\|MAX_PAIRS\): u64 = \).*/\1$limit/" pkg/exec/worker.blood
sed -i "s/^\(priv const \(PARCEL_PAIRS\|PARCEL_MATCHES\): u64 = \).*/\1$limit/" pkg/exec/parcels.blood
sed -i "s/^\(pub const BATCH: u64 = \).*/\1$rows/" pkg/exec/vector.blood pkg/parquet/cursor.blood
changed=$(grep -c "^priv const \(HEAVY_PAIRS\|SHARED_PAIRS\|MAX_PAIRS\|PARCEL_PAIRS\|PARCEL_MATCHES\): u64 = $limit$" pkg/exec/worker.blood pkg/exec/parcels.blood | awk -F: "{ n += \$2 } END { print n }")
[ "$changed" = 5 ] || { echo "a limit has moved: $changed of 5 set" >&2; exit 1; }
blood pkg fetch
blood build iceblood.main --dev -o "$out"
