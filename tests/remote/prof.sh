#!/bin/bash
# prof.sh BIN BUCKET FILE..: perf over HTTPS, all queries together
. "$(dirname "$0")/place.sh"; b=$1; l=$2; shift 2; O=$(mktemp -d); P=${PERF:-perf}; i=0
for q in "$@"; do i=$((i+1)); "$P" record -e cpu-clock -q -F 999 -o "$O/$i.data" "$HERE/ib.sh" "$b" "$l" --file "$q" >/dev/null 2>&1; done
for f in "$O"/*.data; do "$P" script -i "$f" -F ip,sym,dso 2>/dev/null; done | awk 'NF{ $1=""; print}' | sort | uniq -c | sort -rn | awk '{s+=$1; l[NR]=$0; n[NR]=$1} END{for(i=1;i<=45&&i<=NR;i++) printf "%5.1f%% %s\n", n[i]*100/s, l[i]; print s}'
