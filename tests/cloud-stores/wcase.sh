#!/bin/bash
# wcase.sh NAME "SERVER ENV" WAREHOUSE K=V... (@P = port): write.py against strict.py
. "$(dirname "$0")/place.sh"
P=$(free_port); rm -f $T/strict.$P; N="$1"; W="$3"; env WRITE=1 $2 python3 strict.py $P > $T/st.$P 2>&1 & S=$!; N="$1"; W="$3"; shift 3
sleep 1; A=(); for x in "$@"; do A+=("${x//@P/$P}"); done
python3 write.py $BIN "$N" "$W" "${A[@]}"; echo "$N $(cat $T/strict.$P)"; grep -v "^404\|^40[19]\|^412" $T/st.$P | head -5; kill $S
