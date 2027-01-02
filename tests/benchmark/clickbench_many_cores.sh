#!/bin/bash
# clickbench_many_cores.sh NAME=GIT_REF...
# Prepares a fresh x86 Ubuntu 24.04 VM with many cores and compares builds of iceblood there with Pivot on ClickBench's 100 partitioned files,
# then the builds with each other on ClickBench's Iceberg entry (SeaweedFS), 10 clients included. Uses ~/ClickBench, ~/builds and ~/out.
# Nothing is sent anywhere. Expects no credentials on the VM, since Pivot and SeaweedFS are other people's programs. The VM shuts down after
# DEADLINE_MINUTES (default 85): start it with terminate-on-shutdown.
#
# ~/out/status has one line per step, in the order of what matters most: hot.txt (repeated runs), cores-*.txt (how many cores each query keeps
# busy), calls-*.txt (system calls and lock waits), iceberg*.txt, clients.txt, cold.txt.
set -eu
here=$(dirname "$(readlink -f "$0")")
sudo shutdown -P +"${DEADLINE_MINUTES:-85}"
mkdir -p ~/out ~/builds ~/parts ~/lake
say() { echo "$(date -u +%T) $*" | tee -a ~/out/status; }
trap 'say "FAILED at line $LINENO"' ERR
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -y >/dev/null
sudo apt-get install -y curl git jq python3 python3-venv clang-18 lld-18 linux-tools-common "linux-tools-$(uname -r)" postgresql-client >/dev/null
for t in clang clang++ ld.lld; do sudo ln -sf /usr/bin/$t-18 /usr/local/bin/$t; done
sudo sysctl -q kernel.perf_event_paranoid=-1 kernel.kptr_restrict=0
[ -d ~/ClickBench ] || git clone -q --depth 1 https://github.com/ClickHouse/ClickBench ~/ClickBench

say "data and builds"
seq 0 99 | xargs -P 25 -I{} curl -sSf --retry 5 -o ~/parts/hits_{}.parquet https://clickhouse-public-datasets.s3.amazonaws.com/hits_compatible/athena_partitioned/hits_{}.parquet &
data=$!
curl -fsSL -o ~/install-blood.sh https://github.com/anomalyco/blood/raw/v0.0.30/tools/install/install.sh
sh ~/install-blood.sh --version 0.0.30 >/dev/null
export PATH=$HOME/.blood/bin:$PATH
[ -d ~/src ] || git clone -q https://github.com/nicosuave/iceblood ~/src
for b in "$@"; do
    git -C ~/src fetch -q origin "${b#*=}"
    git -C ~/src checkout -q FETCH_HEAD
    (cd ~/src && blood pkg fetch >/dev/null 2>&1 && blood build iceblood.main --release --symbols -o ~/builds/"${b%%=*}" > ~/out/build-"${b%%=*}".log 2>&1)
    say "built ${b%%=*} $(git -C ~/src rev-parse --short=8 HEAD)"
done
wait $data
say "data"
first=${1%%=*} last=${*: -1} last=${last%%=*}
cd ~/ClickBench/pivot-parquet-partitioned
./install > ~/out/install-pivot.log 2>&1
ln -f ~/parts/hits_*.parquet .
{ ./start; for _ in $(seq 100); do ./check && break; sleep 0.2; done; ./load; ./stop; } > ~/out/load-pivot.log 2>&1
{ lscpu; free -g; uname -a; ~/.pivot/cli/latest/pivot --version; git -C ~/ClickBench log -1 --format=%H; } > ~/out/machine 2>&1 || true
~/builds/"$first" --no-init --folder ~/lake "CREATE VIEW hits AS SELECT * REPLACE (make_date(EventDate) AS EventDate) FROM read_parquet('$HOME/parts/hits_*.parquet', binary_as_string = true)" >/dev/null
sed 's/toDateTime(EventTime)/epoch_ms(EventTime * 1000)/g' ~/ClickBench/duckdb-parquet/queries.sql > ~/queries.sql
cat ~/parts/*.parquet > /dev/null

args=()
for b in "$@"; do args+=(--build "${b%%=*}=$HOME/builds/${b%%=*}"); done
entries() { python3 "$here/clickbench_entries.py" --clickbench ~/ClickBench --file "$HOME/parts/hits_*.parquet" "$@"; }
entries --out ~/out/hot.json "${args[@]}" --entry pivot-parquet-partitioned --runs 8 --warm > ~/out/hot.txt 2>&1
say "repeated runs"

behind=$(python3 - <<'P'
import json, os
s = json.load(open(os.path.expanduser("~/out/hot.json")))
ours, theirs = [v for k, v in s.items() if "pivot" not in k][-1], s["pivot-parquet-partitioned"]
gap = {q: min(r[1:]) - min(theirs[q][1:]) for q, r in ours.items() if r and theirs[q]}
print(",".join(sorted(gap, key=gap.get, reverse=True)[:16]))
P
)
python3 "$here/cores_busy.py" ~/builds/"$last" ~/lake ~/queries.sql "$behind" --few 8 > ~/out/cores-few.txt 2>&1 || true
say "cores for $behind"
serve() { # BUILD: starts it, sets $server
    setsid "$1" serve --no-init --folder ~/lake --allow-paths --listen 127.0.0.1:8123 >/dev/null 2>&1 & server=$!
    for _ in $(seq 100); do curl -s -o /dev/null http://127.0.0.1:8123/v1/query --data-binary 'SELECT 1' && break; sleep 0.1; done
    kill -0 $server # else another server has the port
}
serve ~/builds/"$last"
for q in ${behind//,/ }; do
    sql=$(sed -n "$((q + 1))p" ~/queries.sql)
    ask() { for _ in $(seq "$1"); do curl -s -o /dev/null --data-binary "$sql" http://127.0.0.1:8123/v1/query; done; }
    ask 5
    { echo "== Q$q, 10 runs"; sudo perf stat -a -e page-faults,context-switches,cpu-migrations -- bash -c "$(declare -f ask); sql=$(printf %q "$sql"); ask 10" 2>&1 | grep -E '[0-9]'; } >> ~/out/calls-stat.txt
    sudo perf trace -a -s -o /tmp/trace -- sleep 2 & trace=$!
    sleep 0.3; ask 10; wait $trace || true
    { echo "== Q$q"; sudo cat /tmp/trace | awk '/^ +[a-z_0-9]+ +[0-9]+ +[0-9]+ +[0-9.]+/ {n[$1] += $2; t[$1] += $4} END {for (k in n) printf "%-16s %8d calls %10.1f ms\n", k, n[k], t[k]}' | sort -k4 -nr | head -8; } >> ~/out/calls-trace.txt
    sudo perf record -q -a -g -e cpu-clock -F 997 -o /tmp/perf.data -- bash -c "$(declare -f ask); sql=$(printf %q "$sql"); ask 10" 2>/dev/null || true
    sudo perf report -f -i /tmp/perf.data --no-children --stdio -g caller,0.5,callee --percent-limit 0.8 2>/dev/null | head -300 > ~/out/calls-stack-q"$q".txt || true
done
kill -- -$server; wait $server 2>/dev/null || true
say "system calls"

# The Iceberg entry: its own scripts load the table once, then each build serves it.
cd ~/ClickBench/iceblood-iceberg
cp ~/builds/"$first" iceblood
ln -f ~/parts/hits_*.parquet .
{ ./install; ./start; for _ in $(seq 100); do ./check && break; sleep 0.2; done; ./load; } > ~/out/load-iceberg.log 2>&1
say "loaded Iceberg"
for b in "$@"; do
    name=${b%%=*}
    ./stop > /dev/null 2>&1 || true
    cp ~/builds/"$name" iceblood
    ./start > /dev/null 2>&1
    for _ in $(seq 100); do ./check > /dev/null 2>&1 && break; sleep 0.2; done
    python3 "$here/clickbench_clients.py" http://127.0.0.1:8123/v1/query queries.sql "$name Iceberg" > ~/out/iceberg-"$name".txt 2>&1 || true
    ./stop > /dev/null 2>&1 || true
    serve ~/builds/"$name"
    python3 "$here/clickbench_clients.py" http://127.0.0.1:8123/v1/query ~/queries.sql "$name Parquet" > ~/out/parquet-"$name".txt 2>&1 || true
    kill -- -$server; wait $server 2>/dev/null || true
    say "10 clients on $name"
done

entries --out ~/out/cold.json --build "$last=$HOME/builds/$last" --entry pivot-parquet-partitioned --runs 3 > ~/out/cold.txt 2>&1
say "all done"
