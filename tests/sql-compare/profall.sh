# profall.sh BIN LAKE QDIR [PERF]: one short profile per query, flat, summed by function. Per query in $OUT/all.
P=${4:-perf}; OUT=${OUT:-$(mktemp -d)}; mkdir -p $OUT; rm -f $OUT/all
for f in $3/*.sql; do n=$(basename $f .sql); $P record -q -o $OUT/d -F 999 $1 --repeat 2 --warehouse $2 --file $f >/dev/null 2>&1; $P report -i $OUT/d --no-children -F sample,symbol 2>/dev/null | grep -v '^#' | grep . | awk -v n=$n '{print n,$0}' >> $OUT/all; done
rm -f $OUT/d
awk '{s=$2; sub(/^[^ ]+ +[^ ]+ +\[.\] /,""); sub(/\$[0-9a-f]+$/,""); sub(/^blood\$[a-z_]+/,""); t[$0]+=s; T+=s} END{for(k in t) printf "%.1f%% %s\n",100*t[k]/T,k}' $OUT/all | sort -rn | head -45
