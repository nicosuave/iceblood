# Benchmark methodology

How the published numbers were measured, by setup. Each report names its build, engine versions and date, and lists where iceblood is slower.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Local Parquet, laptop](#local-parquet-laptop) | [TPC-H SF100](local-parquet.md), [TPC-H SF10](tpch-sf10-local.md), [ClickBench](clickbench.md) | Local Parquet files | Apple M5 Pro, 18 threads, 64 GB |
| [Local Parquet, Linux VM](#local-parquet-linux-vm) | [ZeroDuck](zeroduck.md) | Local Parquet files | Linux ARM64 VM on the laptop, 18 CPUs, 40 GB |
| [Iceberg on R2](#iceberg-on-r2) | [TPC-H SF10](tpch-sf10.md), [TPC-DS SF10](tpcds-sf10.md) | Iceberg tables in Cloudflare R2 over HTTPS | 64-core ARM, 16 cores and 32 GB per engine |
| [Local Parquet, x86](#local-parquet-x86) | [Quixote on local Parquet](quixote.md) | Local Parquet files | 4 x86 cores, 16 GB |

## Engine versions

| Engine | Version | Reports |
|---|---|---|
| iceblood | 0.4.0 (fed70725), a public release | ClickBench, warm, TPC-H SF10 (local) |
| | 0ea162d1 | TPC-H SF100 and ClickBench, first runs |
| | 6bc7bb15 | TPC-H SF100, warm, ZeroDuck |
| | 0.1.2 (051bf2c6), a public release | TPC-H SF10 (R2), TPC-DS SF10 |
| | d0fc1b74, and 2bb1fd09 for the laptop's first runs | Quixote on local Parquet |
| | 5660047 | [WebAssembly](../webassembly.md#performance) |
| DuckDB | 2.0.1 (8d78114e90), extensions `iceberg` f979b5b28a and `httpfs` f71cfdb4bf | All |
| DuckDB-Wasm | 1.33.1-dev57.0 (`eh` bundle) | WebAssembly |
| ClickHouse | `clickhouse-local` 26.12.10.4 | ClickBench, warm |
| | `clickhouse-local` 26.12.2.9 | ClickBench, first runs |
| | `clickhouse-local` 26.12.7.8 | TPC-H SF10, TPC-DS SF10 |
| Quixote | 0.6.0, from source (61c1107c) and from PyPI | ClickBench, warm, TPC-H SF10 (local) |
| | main at aed2abd9, reports 0.5.1 | TPC-H SF100, ClickBench, first runs |
| | 0.5.1 from PyPI; for the laptop's first runs 0.5.1 (1c91c980) and main (aed2abd9), both from source | Quixote on local Parquet |
| Polars | 2.2.0 | TPC-H SF100, TPC-H SF10, TPC-DS SF10 |
| DataFusion | 56.0.0, Python package | TPC-H SF100, ClickBench, TPC-H SF10, TPC-DS SF10 |
| blood_sql | 0.1.0 at [adf9c346](https://github.com/pauldix/blood_sql) | TPC-H SF100, TPC-H SF10 (local), ClickBench |
| Pivot | [0.1.2](https://github.com/pivotlake/pivot) (5ea1eb68), built from source for macOS without profile-guided optimization, as its authors have no macOS release | ClickBench, TPC-H SF10 (local) |
| Lakeserve | [0.2.1](https://github.com/contrastdata/lakeserve), its macOS release | TPC-H SF100, TPC-H SF10 (local), ClickBench |
| ZeroDuck | [5f97ac9](https://github.com/kamikaz1k/zeroduck), which has no releases | ZeroDuck |

iceblood's versions are releases or commits of this repository.

## Rules for every setup

- **SQL through the planner**: iceblood and the engines in rows without a remark start from SQL text, the same for all except where a setup says otherwise. No query has a hand-written plan or special handling in iceblood. Rows with hand-written plans of other engines are labeled.
- **Same data**: all engines of a table read the same files, unless the report is about different sources.
- **Speedup** is the geometric mean over the queries of the other engine's time divided by iceblood's. Below 1x iceblood is slower.
- **Cold, first run**: a new process. Files are in the operating system's page cache, or in the object store.
- **Warm**: the query is repeated in the same process, except for `clickhouse-local` and blood_sql in the laptop reports.
- **Queries that an engine can't run** are listed. A geometric mean covers the queries that all engines of its table run.

## What favors iceblood

- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, and uses more memory for it. DuckDB and ClickHouse, as configured here, cache file contents as stored; on local files, the other engines except Pivot and Lakeserve, which also keep decompressed pages, read them again from the page cache. The local reports have a row without the data cache.
- **Tuning**: iceblood was developed against an S3 simulator and these query sets. The other engines run with their defaults and the settings listed below.
- **Output**: on local files, iceblood prints CSV from a native process, while Quixote, Polars and DuckDB build Arrow tables in Python.
- **A process per query**: in the laptop reports, `clickhouse-local` and blood_sql start a new process for each query, the others run all queries in one.
- **No first runs at SF10**: the laptop reports have them for TPC-H SF100 and ClickBench. At SF10, in an earlier build, iceblood was slower than Quixote on them: see [Quixote on local Parquet](quixote.md).

## What favors the other engines

- **Opening tables**: on local files, `CREATE VIEW` isn't part of the other engines' times. On R2 it isn't either, although it already reads metadata there; the per-query tables also list the cold times with it. iceblood opens its tables inside the query, so its times always include it.
- **Threads**: on R2, DuckDB and ClickHouse get four threads per core, because they are mostly faster with them.
- **Memory**: on R2, Polars and DataFusion run without a memory limit.
- **Opened scans**: Quixote's SQL row in the laptop reports reads the files' footers before the timer starts.
- **Hand-written plans** of Quixote and Polars skip SQL parsing and optimization.

## Local Parquet, laptop

[Quixote](https://quixote.sh)'s own benchmark suite with iceblood, Pivot, Lakeserve, blood_sql and settings for DataFusion added. ClickBench, warm, and TPC-H SF10 were measured on 2026-12-29 with the suite of version 0.6.0; TPC-H SF100 and the first runs on 2026-12-26 and 27 with the suite at commit aed2abd9. The other engines' settings and queries, and Quixote itself, are unchanged.

| Parameter | Value |
|---|---|
| Machine | Apple M5 Pro laptop (Mac17,9), 18 cores, 64 GB, macOS 27.2.1, on AC power, lid closed. CPU clocks weren't recorded |
| TPC-H SF100 | 600 million lineitem rows; 24.3 GB of Parquet, one file per table, written by DuckDB 2.0.1: Zstandard, 65,536 rows per row group, no page index |
| TPC-H SF10 | 60 million lineitem rows, from the same generator |
| ClickBench | 99,997,497 rows; ClickHouse's official 100-file Parquet set, converted once by the suite with PyArrow 26.0.0 (text as UTF-8, real dates and timestamps): 10.9 GB, Zstandard, 250,000 rows per row group, no page index |
| Runs, warm | Per round, each query once untimed and three times timed. Reported: the median of the three rounds' medians, on TPC-H SF100 of the nine timed runs |
| First runs | Per round, each query three times, each time in a new process or on a new server. The clock starts once the engine has started, and includes registering the tables. Files are in the page cache. Reported: the median of the nine |
| Processes, warm | One per engine and round for all queries. **`clickhouse-local` and blood_sql get a new process for each query**, which also makes the untimed run |
| Rounds | 3. Round 2 has the engine order of round 1 backwards; round 3 starts a third of the way into it, on TPC-H SF100 and first runs three places into it |
| Cooldown | Before every engine: at least 60 seconds without load, then until the GPU sensor reads 45 °C or less, for at most 20 minutes, and five minutes without keyboard or trackpad input. In an earlier series, engines that started on a warm laptop were about 20% slower |
| Caches | Before every engine in every round, a script drops the Parquet files from memory (`msync` with `MS_INVALIDATE`), reads them again in order, and waits 15 seconds. Where macOS keeps the pages of a file changes scan times: in the worst state seen, single iceblood queries were up to 24% slower. In the series before, without the reload, the other engines' totals on TPC-H were within 1.5% of these. The reload changes totals on ClickBench by 2% or less |
| Time | iceblood: planning, execution and writing CSV to `/dev/null`, as it reports them itself. blood_sql: up to the complete result, by its own `--timing`, without printing it. Python packages: the call, up to a finished Arrow table, timed by the suite. Pivot and Lakeserve are servers on the same machine, asked over PostgreSQL's protocol and Spark Connect: the client's time up to the complete result |
| Results | Every query of every engine is checked in every round against DuckDB 2.0.1 on the same files. All were correct. Lakeserve's Q28 of ClickBench is checked against DuckDB's answer under Java's rule for patterns, where a dot matches no carriage return: 5 of 100 million rows fall into other groups |

| Engine | Build | Settings (18 threads for all) | Kept in memory between queries |
|---|---|---|---|
| iceblood | macOS build of CI | `--workers 18`, in 0.4.0 also `--without join-cache`: by default it keeps the hash tables of joins over Iceberg tables between queries, which the suite doesn't allow | File contents and decompressed pages, up to a quarter of the memory; footers |
| iceblood, no data cache | The same | The same, and `--cache-memory 0` | Footers |
| Quixote, hand-written plans | From source, `-O2` | One runtime for all queries. Defaults: 8 I/O threads, 55 GB memory limit, 13.7 GB per query, no spilling | See its suite |
| Quixote, SQL | The same | The same, over opened scans: footers are read before the timer starts | Footers |
| Quixote, SQL, PyPI package | PyPI, `quixote-engine` 0.6.0 | As the row above. The README shows the faster build | Footers |
| Polars, hand-written plans | PyPI | `collect()` with the engine `auto` | See Quixote's suite |
| DuckDB | PyPI | Default memory limit. The metadata cache row sets `parquet_metadata_cache = true` | Footers, with the metadata cache |
| blood_sql | Built for macOS ARM64 with Blood 0.0.21, without two `mallopt` calls that macOS lacks | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`, no memory limit | Nothing between queries |
| Pivot | Rust release build of 0.1.2 for macOS ARM64, without profile-guided optimization, which its authors' Linux releases have, so it may be slower than one of those. It reads with blocking calls there, on Linux through io_uring | `workers: 18`, `compact: false`, so that it reads the same files; otherwise defaults, with a buffer pool of 80% of the memory. `_RJEM_MALLOC_CONF=background_thread:false`, as jemalloc's background thread doesn't start on macOS | Compressed and decompressed pages, and query plans. With `PIVOT_DECOMPRESSED_CACHE=false` compressed pages and plans |
| Lakeserve | Official release | `execution.default_parallelism=18`, `memory.fraction=0.85`, `memory.query_fraction=1`, `lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`. The row that keeps join tables has `lakeserve.reuse.rows=false` instead of `lakeserve.reuse.enabled=false` | Decompressed pages, except in the row without the data cache |
| DataFusion | PyPI | Defaults, with `target_partitions` and `TOKIO_WORKER_THREADS` at 18. Filter pushdown, a row of the suite, sets `pushdown_filters` and a metadata cache of 4 GB. Filter pushdown and reordering, our addition, sets `pushdown_filters` and `reorder_filters`; on TPC-H SF100 and first runs the row called filter pushdown has these settings | Not examined |
| ClickHouse, `clickhouse-local` | Official release | `max_threads = 18, use_query_condition_cache = 0`, default memory limit. Its times are in whole milliseconds | Footers, schemas, row counts and join sizes, between the runs of one query |

blood_sql reads the files instead of mapping them. Mapping is its default and takes the same time on Linux, by its author's measurements. On macOS it is much slower: 41.5 s instead of 21.8 s on TPC-H SF100, 9.53 s instead of 8.90 s on ClickBench.

On ClickBench, warm, and TPC-H SF10 all rows are from one session, in which the engines took turns. On TPC-H SF100, warm, Lakeserve ran in the hours before the others, with DuckDB as the control, within 0.5%. Of the first runs, iceblood's are from 2026-12-27 and the others' from the 26th and 27th, with DuckDB as the control, within 0.4%.

Lakeserve's condition cache remembers which blocks of 8,192 rows a filter matched nowhere, so that a repeated query skips them. That is part of a result, which the suite doesn't allow to be kept. ClickHouse's query condition cache does the same and is off as well. Pivot has no such cache. DataFusion's filter pushdown and reordering are the settings of `clickbench_pushdown` in its own `benchmarks/bench.sh`, which has no such row for TPC-H.

TPC-H uses the suite's SQL text for iceblood and Quixote, and DuckDB's built-in text for DuckDB and DataFusion. ClickBench uses the suite's SQL for all, with ClickHouse's names for a few functions. Quixote has no hand-written plans for ClickBench.

In Quixote's repository, with the runner for iceblood added:

```sh
uv run --no-sync python benchmarks/tpch/generate.py                                # TPC-H SF100
uv run --no-sync python benchmarks/clickbench/prepare.py                           # ClickBench
uv run --no-sync python benchmarks/tpch/suite.py --condition warm-session --data-dir build/tpch-data/sf100 \
  --out-dir OUT --engines ENGINE --threads 18 --runs 3 --lock LOCKFILE
uv run --no-sync python benchmarks/clickbench/suite.py --condition warm-session --data-dir build/clickbench-data/partitioned \
  --out-dir OUT --engines ENGINE --threads 18 --runs 3 --lock LOCKFILE
```

First runs have `--condition first-run`.

`ENGINE` is `iceblood`, `iceblood-no-data-cache`, `quixote` (hand-written plans), `quixote-sql-open`, `polars`, `duckdb`, `duckdb-metadata-cache`, `blood-sql`, `clickhouse-local`, `pivot`, `pivot-no-data-cache`, `lakeserve`, `lakeserve-no-data-cache` or `lakeserve-join-reuse`. The runner starts iceblood as:

```sh
iceblood --no-init --mode csv --workers 18 [--without join-cache] --temp DIR [--cache-memory 0]
```

**First runs at SF10** (iceblood 2bb1fd09, 2026-12-24): the same laptop and suite, three rounds with alternating engine order, but without cooldowns. Quixote was built from source: 0.5.1 is its release tag (1c91c980), main is aed2abd9.

## Local Parquet, Linux VM

ZeroDuck runs on Linux only, so it runs beside iceblood and DuckDB in one container.

| Parameter | Value |
|---|---|
| Machine | The laptop above; OrbStack's Linux ARM64 VM with 18 CPUs and 40 GB, Ubuntu 24.04 container |
| Data | The laptop's ClickBench files, copied to the VM's own disk and in its page cache |
| Rounds | 3. The engines take turns within each query, in random order |
| Processes | A new one for each engine, query and round, which runs the query four times. ZeroDuck starts a process for every run |
| Reported | Medians over the rounds of the first run, and of the fastest of the other three |
| Limits | 18 threads, and 8 in a second series, and 22 GiB per engine. ZeroDuck always takes 8 threads and has no memory setting |

| Engine | Settings | Clock |
|---|---|---|
| iceblood | `--workers 18` or `--workers 8`, `--cache-memory 0` without the data cache | Its own: planning, execution and output |
| ZeroDuck | Its default reader, `shared`. The table is renamed to `t` and dates are written as day numbers, which it requires | Its whole process |
| DuckDB | `parquet_metadata_cache = true`, from Python | The call, up to the complete result |

```sh
python3 tests/benchmark/local_parquet.py clickbench DATA_DIR REFERENCE_DB --sql SQL_DIR iceblood=iceblood:./iceblood zeroduck=zeroduck:./zeroduck duckdb=duckdb:python3 \
  --threads 18 --memory 22 --rounds 3 --repeat 4 --out samples.jsonl
```

## Iceberg on R2

| Parameter | Value |
|---|---|
| Machine | 64 ARM cores. Every engine is pinned to the same 16 with `taskset`. The machine was shared: the load of everything else on it was recorded for each run, and was close to nothing |
| Store | A private Cloudflare R2 bucket over HTTPS |
| Tables | Iceberg, the same for every engine: one snapshot per table, no deletes, no partitions, 5.1 GB of Parquet for both suites |
| Cold | The first query of a new process |
| Warm | The next runs in the same process: three for engines that cache data, one for iceblood without its data cache, Polars and DataFusion, which download the data again |
| Rounds | 3. The engines take turns within each query, and the one that starts changes with the query and the round |
| Reported | Medians over the 3 cold runs and over all warm runs |
| Opening | The time for creating views or tables, not part of the cold time; the per-query tables list the cold time with it too. iceblood opens its tables inside the query, so its cold time includes it |
| Received data | What the network interface received during the process |
| Results | Compared with DuckDB on native tables: all rows, in any order, within a relative difference of 1e-9 or the rounding of the digits shown |

The link, measured before each round:

| Before | 1 connection | 8 | 64 | 256 | First byte of 4 kB, median |
|---|---:|---:|---:|---:|---:|
| TPC-H 1 | 0.55 Gbit/s | 3.7 Gbit/s | 28.0 Gbit/s | 25.7 Gbit/s | 61 ms |
| TPC-H 2 | 0.56 Gbit/s | 3.9 Gbit/s | 26.1 Gbit/s | 24.3 Gbit/s | 67 ms |
| TPC-H 3 | 0.55 Gbit/s | 3.5 Gbit/s | 25.3 Gbit/s | 24.7 Gbit/s | 63 ms |
| TPC-DS 1 | 0.12 Gbit/s | 0.9 Gbit/s | 7.0 Gbit/s | 27.1 Gbit/s | 75 ms |
| TPC-DS 2 | 0.54 Gbit/s | 2.9 Gbit/s | 14.5 Gbit/s | 18.7 Gbit/s | 61 ms |
| TPC-DS 3 | 0.54 Gbit/s | 3.0 Gbit/s | 20.9 Gbit/s | 18.4 Gbit/s | 64 ms |

| Engine | Reads | Threads | Memory |
|---|---|---:|---|
| iceblood | Iceberg | 16 | 32 GB, of which 8 GB data cache |
| iceblood, no data cache | Iceberg | 16 | 32 GB |
| DuckDB | Iceberg (`iceberg_scan`) | 64 | 32 GB, its cache included |
| DuckDB, Parquet files | The tables' Parquet files, with `enable_http_metadata_cache` and `parquet_metadata_cache` | 64 | 32 GB, its cache included |
| ClickHouse | Iceberg (`IcebergS3`) | 64 | 32 GB, and an 8 GB page cache |
| Polars | Iceberg (`scan_iceberg`, native reader); hand-written plans for TPC-H, the SQL text for TPC-DS | 16 | No limit |
| DataFusion | The tables' Parquet files | 16 | No limit |
| DataFusion, filter pushdown | The same, with `pushdown_filters` and `reorder_filters` | 16 | No limit |

- **ClickHouse** runs without the query condition cache, with NULL settings that follow the SQL standard, and with `--memory_worker_use_cgroup=0`. Without that it counts the memory of everything else on the machine as its own and refuses the queries.
- **IPv6**: iceblood 0.1.2 also tries the store's IPv6 addresses, which this machine can't reach. Those connections fail at once and the requests are sent again, about 100 to 200 in a cold TPC-H Q3. Its times include that.
- **ClickHouse fails 6 of the 99 TPC-DS queries** (Q36, Q47, Q49, Q57, Q66, Q75) with errors about names, nested aggregates or types. Averages that include it cover the other 93.
- No run was repeated.
- **Quixote and blood_sql** aren't included, because the versions tested only read local files.
- The tables are made by [remote.py](../../tests/benchmark/remote.py) from the record of every run.

## Local Parquet, x86

TPC-H and TPC-DS at SF1 and SF10, 4 threads and 8 GiB for each engine, process startup and `CREATE VIEW` excluded, random engine order, results compared. First run is the first execution in a new process, warm the faster of the next two; medians over 3 rounds for TPC-H SF1, 2 otherwise. DuckDB runs with `parquet_metadata_cache`. Details: [Quixote on local Parquet](quixote.md#setup).

```sh
python3 tests/benchmark/make_local.py tpch 10 DIR EXTENSION
python3 tests/benchmark/local_parquet.py tpch DATA_DIR REFERENCE_DB iceblood=iceblood:./iceblood quixote=quixote:PYTHON duckdb=duckdb:PYTHON --out samples.jsonl
```
