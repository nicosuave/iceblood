#!/bin/bash
# all.sh [small]: every set of queries on its tables, then the comparison. "small" leaves out the TPC-H tables,
# which are at scale factor $SF, else 10.
# The answers go to a new directory each time.
here=$(cd "$(dirname "$0")" && pwd); export OUT=$(mktemp -d "${TMPDIR:-/tmp}/iceblood-scan-XXXXXX"); echo "answers in $OUT"
while read l g; do case "$1:$l" in small:tpch*) continue;; esac; "$here/run.sh" $l "$g" || exit; done <<X
text q*.sql
uuid r*.sql
eqd v*.sql
eqd o*.sql
stat k*.sql
stat p*.sql
stat w*.sql
nest x*.sql
decw m*.sql
dec g*.sql
decf g*.sql
tpch-sf${SF:-10}-deletes d*.sql
tpch-sf${SF:-10}-dated d*.sql
tpch-sf${SF:-10}-deletes t*.sql
tpch-sf${SF:-10}-dated c*.sql
tpch-sf${SF:-10}-dated j*.sql
tpch-sf1-small y*.sql
X
python3 "$here/cmp.py" "$OUT"
