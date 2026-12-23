#!/bin/bash
# case.sh NAME "SERVER ENV" "CLIENT ENV (P=port)" WAREHOUSE [query file]
. "$(dirname "$0")/place.sh"
P=${PORT:-$(free_port)}; rm -f $T/strict.$P
env $2 python3 strict.py $P > $T/st.$P 2>&1 & S=$!
for i in $(seq 50); do (echo > /dev/tcp/127.0.0.1/$P) 2>/dev/null && break; sleep .1; done
W=(); [ "$4" != - ] && W=(--warehouse "${4//@P/$P}")
s=$(date +%s.%N)
O=$(eval "env -i PATH=$PATH HOME=$T/emptyhome NO_PROXY=127.0.0.1 ${3//@P/$P} timeout 60 $BIN" '"${W[@]}"' --stats --file ${5:-q1.sql} 2>&1)
t=$(echo "$(date +%s.%N)-$s"|bc)
OK=FAIL; echo "$O" | grep -q '^3000000,4499998500000,1498334335,item number 100000049 ,item number 999999853' && OK=ok
echo "$OK $1 ${t:0:5}s $(cat $T/strict.$P 2>/dev/null)"; [ $OK = FAIL ] || [ -n "$V" ] && echo "$O" | grep -v ScanStats | cut -c1-300 | head -8 && head -5 $T/st.$P
kill $S
