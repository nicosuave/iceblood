# Benchmark scripts

Environment setup and analysis scripts for [apps/bench](../../apps/bench/README.md).

| Script | Description |
|---|---|
| `series.py plan\|make\|link\|run\|report` | Builds the lakes and runs all queries in rounds, resumable, with one memory limit for every engine; for macOS, which has no core pinning, and Linux |
| `tls.py DIR` | Starts nginx as a TLS terminator in front of `s3sim`, with a self-signed CA |
| `pin.py LAKE_DIR` | Pins the lake's files in the page cache, to exclude store disk I/O |
| `fallback.py DIR` | Rewrites Parquet files to force dictionary fallback; used by `bench make --rewriter` for the `fallback` layout |
| `rank.py RESULT.md` | Ranks the queries of a `bench run` by latency ratio per baseline |
| `summary.py [RESULT.md..]` | Geometric mean times per engine from a page's per-query results: the tables of the README and `docs/benchmarks` |
| `laptop.py [--short] SAMPLES.csv` | Totals, speedups, spread between rounds and per-query times of the laptop reports, from every timed run |
| `remote.py RUNS.csv [LEFT_OUT_ENGINE..]` | The tables of the reports on R2, from the record of every run in `r2/`. The reports are off until they are measured again; the last ones are in commit de92a4ca |
| `builds.py LAKE QUERIES NAME=BINARY..` | Wall and CPU time of each query with several builds of iceblood on local Parquet files, to find plans that became worse, and where the last build is behind the fastest. `tests/rewrites/data.py` makes tables for it |
| `concurrent.py ENGINE STREAMS` | TPC-H throughput with concurrent query streams, with result verification and bytes read |
| `clients.py ENGINE MIX CLIENTS..` | Throughput, latency percentiles, CPU use and memory with many clients that repeat short queries or TPC-H, on `iceblood serve`, a ClickHouse server or one DuckDB process, with result verification. `--beside tpch`, `insert` or `merge` keeps other clients busy meanwhile |
| `crowd.py ENGINE LAKE CLIENTS..` | Throughput, latency, errors and peak memory (private and shared) of `iceblood serve`, a ClickHouse server or one DuckDB process with up to thousands of clients: short queries, memory-hungry ones or both, new connections, idle ones, slow readers, clients that leave |
| `overlap.py S3SIM ROOT FOLDER NAME=ICEBLOOD..` | Latency, bytes, requests and open connections of cold queries on `iceblood serve` that arrive together: the same query, overlapping columns, staggered starts, unrelated tables, for several builds. `--net` sets the link |
| `large_results.py ENGINE MILLIONS..` | Time to the first batch, throughput and peak memory of large results read as Arrow streams from `iceblood serve`, a ClickHouse server or DuckDB in process, also by a slow client and one that hangs up |
| `group_phases.py BIN CLICKHOUSE FILES` | Core-ms by phase (decode, probe, stage, merge) of ClickBench groupings in iceblood and ClickHouse, from `perf` call stacks |
| `clickbench_entries.py` | ClickBench on one `hits.parquet`, several builds of iceblood against other engines' own ClickBench entries, in turns, with a new server and a dropped page cache for each query |
| `clickbench_vm.sh NAME=GIT_REF..` | Prepares a fresh x86 Ubuntu 24.04 VM, builds the refs, runs `clickbench_entries.py` with CtrlB and Pivot, then each query with 1 to 16 workers |
| `clickbench_many_cores.sh NAME=GIT_REF..` | The same on a VM with many cores, against Pivot on the partitioned files and through ClickBench's Iceberg entry: repeated and first runs, busy cores and system calls of the queries that are most behind, 10 clients |
| `clickbench_clients.py URL QUERIES NAME` | Best warm time of each ClickBench query on a running server, then queries a second with 10 clients |
| `cores_busy.py ICEBLOOD LAKE QUERIES Q..` | How many cores a warm query keeps busy, and what runs while few are |
| `conditions.py SUITE LAKE` | Cold latency vs. DuckDB across table sources (Iceberg, Parquet) and metadata cache states |
| `warm.py SUITE LAKE` | Repeated queries in one process vs. DuckDB with its metadata and data caches. For both scripts, `SUITE` can be a folder of `.sql` files |
| `cold_builds.py ROUNDS QUERIES NAME=BINARY... [duck]` | Cold-process TPC-H or TPC-DS latency, CPU time, requests and bytes of several builds, interleaved, and of DuckDB with warm metadata |
| `hangs.py ICEBLOOD LAKE..` | Runs all TPC queries repeatedly with a time limit; reports runs that don't end, fail or change their result |
| `duckdb_versions.py SUITE LAKE_DIR NAME=PYTHON..` | Latency of several DuckDB versions over local Parquet files, without httpfs |
| `local_parquet.py SUITE DATA_DIR REFERENCE_DB NAME=ENGINE:PATH..` | Latency of iceblood, Quixote, blood_sql, ZeroDuck, Lakeserve, Pivot and DuckDB over the same local Parquet files, with result verification |
| `versions.py` | Module: the engines' versions, which every script and `bench run` print above their results |
| `more_suites.py job\|group\|join DATA BIN` | Latency, first run, warm and cold, of the Join Order Benchmark and the H2O.ai db-benchmark over local Parquet against DuckDB, with result verification |
| `more_suites_make.py imdb\|group\|join ..` | Writes the Parquet files for `more_suites.py` |
| `make_local.py SUITE SF DIR EXTENSION` | Writes the Parquet files and reference database for `local_parquet.py` |
| `estimates.py BIN QUERIES --folder TABLES\|--views PARQUET` | How far the planner's row counts of joins are off, from `EXPLAIN ANALYZE`, for one build or two |
| `stages.py BINARY QUERY.sql [WORKERS]` | CPU time per package and function, and idle cores during serial parts, from `perf` samples |
| `kept_pages.py BIN [BIN]` | Warm latency of a filtered sum over a file with 39,000 pages that all fit in the page cache, for one build or two |
| `memory.py` | Resident memory of `iceblood serve` after each query |

Full SF10 run on four cores, with the store on the last core:

```sh
taskset -c 3 ./s3sim --port 9100 s3root &
python3 tests/benchmark/tls.py /tmp/tls
./bench make --suite tpcds --sf 10 --root s3root --extensions "$EXT" plain
python3 tests/benchmark/pin.py s3root/lake/tpcds-sf10-plain &
./bench run --suite tpcds --sf 10 --root s3root --extensions "$EXT" --tls localhost:9443 --ca /tmp/tls/ca.pem \
  --cpus 0-2 --threads 3 --other-threads 12 --total-mbps 600 --engines iceblood,duckdb,clickhouse \
  --rounds 2 --again 2 --queries all plain > tpcds.md
python3 tests/benchmark/rank.py tpcds.md
```

- `s3sim` answers `If-None-Match` with 304, as S3 does, so a static catalog on it sends unchanged tables once. Builds before December 25, 2026
  sent them each time.
- Unset `HTTPS_PROXY`, or store requests may go through the proxy.
- Pass a native DuckDB binary with `--duckdb`: PyPI's `duckdb` command is a Python wrapper that adds interpreter startup to every process.
- Don't compile or run tests on the host during a measurement.
- If extensions.duckdb.org is unreachable, install the extensions from the `duckdb-core-ext-*` packages on PyPI.
