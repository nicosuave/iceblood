#!/bin/bash
# clickbench_vm.sh NAME=GIT_REF...
# Prepares a fresh x86 Ubuntu 24.04 VM and runs clickbench_entries.py on it: builds of iceblood, CtrlB and Pivot on ClickBench's single
# hits.parquet (100M rows). Uses ~/ClickBench, ~/builds and ~/out. Nothing is sent anywhere. Expects no credentials on the VM, since
# the other engines are other people's programs. The VM shuts down after DEADLINE_MINUTES (default 175): start it with terminate-on-shutdown.
#
# ~/out/status has one line per step, ~/out/all.json the times. Then: the large groupings on the 100 partitioned files (parts.json), CPU
# time, page faults and call stacks of four of them per build (cost-*.txt, perf-*.txt), and the first build with 1 to 16 workers (scaling).
set -eu
here=$(dirname "$(readlink -f "$0")")
sudo shutdown -P +"${DEADLINE_MINUTES:-175}"
mkdir -p ~/out ~/builds
say() { echo "$(date -u +%T) $*" | tee -a ~/out/status; }
trap 'say "FAILED at line $LINENO"' ERR
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -y >/dev/null
sudo apt-get install -y curl git jq python3 clang-18 lld-18 linux-tools-common "linux-tools-$(uname -r)" postgresql-client >/dev/null
for t in clang clang++ ld.lld; do sudo ln -sf /usr/bin/$t-18 /usr/local/bin/$t; done
[ -d ~/ClickBench ] || git clone -q --depth 1 https://github.com/ClickHouse/ClickBench ~/ClickBench

say "data and builds"
hits=~/ClickBench/hits.parquet
curl -sSf --retry 5 -C - -o "$hits" https://clickhouse-public-datasets.s3.amazonaws.com/hits_compatible/hits.parquet &
data=$!
curl -fsSL -o ~/install-blood.sh https://github.com/anomalyco/blood/raw/v0.0.25/tools/install/install.sh
sh ~/install-blood.sh --version 0.0.25 >/dev/null
export PATH=$HOME/.blood/bin:$PATH
[ -d ~/src ] || git clone -q https://github.com/nicosuave/iceblood ~/src
for b in "$@"; do
    git -C ~/src fetch -q origin "${b#*=}"
    git -C ~/src checkout -q FETCH_HEAD
    (cd ~/src && blood pkg fetch >/dev/null 2>&1 && blood build iceblood.main --release --symbols -o ~/builds/"${b%%=*}" > ~/out/build-"${b%%=*}".log 2>&1)
    say "built ${b%%=*} $(git -C ~/src rev-parse --short=8 HEAD) $(~/builds/"${b%%=*}" --version 2>&1 | head -1)"
done
wait $data
say "data $(stat -c %s "$hits") bytes"

for e in ctrlb pivot-parquet; do
    cd ~/ClickBench/$e
    ./install > ~/out/install-$e.log 2>&1
    ln -f "$hits" hits.parquet
    ./start > ~/out/start-$e.log 2>&1
    for _ in $(seq 100); do ./check >/dev/null 2>&1 && break; sleep 0.2; done
    ./load > ~/out/load-$e.log 2>&1
    ./stop
    say "loaded $e"
done
{ lscpu; free -g; uname -a; grep CTRLB_IMAGE= ~/ClickBench/ctrlb/config.sh; ~/.pivot/cli/latest/pivot --version; git -C ~/ClickBench log -1 --format=%H; } > ~/out/machine 2>&1 || true
sync

args=()
for b in "$@"; do args+=(--build "${b%%=*}=$HOME/builds/${b%%=*}"); done
python3 "$here/clickbench_entries.py" --clickbench ~/ClickBench --file "$hits" --out ~/out/all.json "${args[@]}" --entry ctrlb --entry pivot-parquet --runs 5 > ~/out/all.txt 2>&1
say "compared"

# The large groupings on the partitioned files, six runs each.
mkdir -p ~/parts
seq 0 99 | xargs -P 10 -I{} curl -sSf --retry 5 -o ~/parts/hits_{}.parquet https://clickhouse-public-datasets.s3.amazonaws.com/hits_compatible/athena_partitioned/hits_{}.parquet
cd ~/ClickBench/pivot-parquet-partitioned
ln -f ~/parts/hits_*.parquet .
{ ./start; for _ in $(seq 100); do ./check && break; sleep 0.2; done; ./load; ./stop; } > ~/out/load-parts.log 2>&1
say "partitioned data"
python3 "$here/clickbench_entries.py" --clickbench ~/ClickBench --file "$HOME/parts/hits_*.parquet" --out ~/out/parts.json "${args[@]}" --entry pivot-parquet-partitioned --runs 6 --queries 5,14,16,18,28,30,31,32,33,34 > ~/out/parts.txt 2>&1
say "compared on partitioned files"

mkdir -p ~/lake
"$HOME/builds/${1%%=*}" --no-init --folder ~/lake "CREATE VIEW hits AS SELECT * REPLACE (make_date(EventDate) AS EventDate) FROM read_parquet('$hits', binary_as_string = true); CREATE VIEW parts AS SELECT * REPLACE (make_date(EventDate) AS EventDate) FROM read_parquet('$HOME/parts/hits_*.parquet', binary_as_string = true)" >/dev/null
sed 's/toDateTime(EventTime)/epoch_ms(EventTime * 1000)/g' ~/ClickBench/duckdb-parquet/queries.sql > ~/queries.sql
sudo sysctl -q kernel.perf_event_paranoid=-1 kernel.kptr_restrict=0
serve() { # BUILD WORKERS: starts it, sets $server
    "$1" serve --no-init --folder ~/lake --allow-paths --workers "$2" --listen 127.0.0.1:8123 >/dev/null 2>&1 & server=$!
    for _ in $(seq 100); do curl -s -o /dev/null http://127.0.0.1:8123/v1/query --data-binary 'SELECT 1' && break; sleep 0.1; done
}
ask() { curl -s -o /dev/null -w '%{time_total}\n' --data-binary "$1" http://127.0.0.1:8123/v1/query; }
usage() { cat $(pgrep -f '^[^ ]*/builds/' | sed 's|.*|/proc/&/stat|') 2>/dev/null | sed 's/.*) //' | awk '{u += $12; s += $13; f += $8} END {print u * 10, s * 10, f}'; }
for b in "$@"; do
    name=${b%%=*}
    for q in 16 32 33 34; do
        sql=$(sed -n "$((q + 1))p" ~/queries.sql | sed 's/FROM hits/FROM parts/')
        serve ~/builds/"$name" 16
        for run in 1 2 3; do
            [ $run = 3 ] && { sudo perf record -q -a -g -e cpu-clock -o /tmp/perf.data -- sleep 30 & perf=$!; sleep 0.5; }
            before=$(usage); wall=$(ask "$sql"); after=$(usage)
            [ $run = 3 ] && { sudo pkill -INT -x perf; wait $perf || true; }
            echo "$before $after" | awk -v q=$q -v r=$run -v w="$wall" '{printf "Q%d run %d wall %s s, user %d ms, system %d ms, faults %d\n", q, r, w, $4 - $1, $5 - $2, $6 - $3}' >> ~/out/cost-"$name".txt
        done
        sudo perf report -i /tmp/perf.data --no-children --stdio -g caller,0.5,callee --percent-limit 0.7 2>/dev/null | head -400 > ~/out/perf-"$name"-q$q.txt || true
        kill $server; wait $server 2>/dev/null || true
    done
    say "profiled $name"
done

# How each query scales: best of 6 warm runs with N workers, all on the first build.
for n in 1 2 4 8 16; do
    serve ~/builds/"${1%%=*}" $n
    q=0
    while IFS= read -r sql; do
        for _ in $(seq 6); do ask "$sql"; done | sort -n | head -1 | sed "s/^/$n $q /" >> ~/out/scaling
        q=$((q + 1))
    done < ~/queries.sql
    kill $server; wait $server 2>/dev/null || true
done
say "all done"
